#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn two_x_schedules_one_generated_frame() {
        let schedule = extrapolation_schedule(0, 20_000_000, 2, 250_000_000).unwrap();
        assert_eq!(schedule.generated_deadlines_ns(), &[30_000_000]);
        assert_eq!(schedule.next_real_estimate_ns, 40_000_000);
    }

    #[test]
    fn three_x_rounds_down_without_float_drift() {
        let schedule = extrapolation_schedule(0, 20_000_000, 3, 250_000_000).unwrap();
        assert_eq!(schedule.generated_deadlines_ns(), &[26_666_666, 33_333_333]);
    }

    #[test]
    fn four_x_schedules_three_generated_frames() {
        let schedule = extrapolation_schedule(0, 20_000_000, 4, 250_000_000).unwrap();
        assert_eq!(
            schedule.generated_deadlines_ns(),
            &[25_000_000, 30_000_000, 35_000_000]
        );
    }

    #[test]
    fn generated_deadlines_are_strictly_ordered_and_before_next_real_estimate() {
        for multiplier in 2..=4 {
            for gap in (multiplier as u64)..1000 {
                let plan = extrapolation_schedule(100, 100 + gap, multiplier, 250_000_000).unwrap();
                let mut last = 100 + gap;
                for &deadline in plan.generated_deadlines_ns() {
                    assert!(last < deadline && deadline < plan.next_real_estimate_ns);
                    last = deadline;
                }
            }
        }
    }

    #[test]
    fn duplicate_or_backwards_capture_time_is_rejected() {
        for timestamp in [10, 9] {
            assert_eq!(
                extrapolation_schedule(10, timestamp, 2, 100),
                Err(PacingError::NonIncreasingTimestamp)
            );
        }
    }

    #[test]
    fn multiplier_must_be_two_through_four() {
        for multiplier in [0, 1, 5, u8::MAX] {
            assert_eq!(
                extrapolation_schedule(10, 20, multiplier, 100),
                Err(PacingError::InvalidMultiplier)
            );
        }
    }

    #[test]
    fn capture_gap_limit_must_be_positive() {
        assert_eq!(
            extrapolation_schedule(10, 20, 2, 0),
            Err(PacingError::InvalidGapLimit)
        );
    }

    #[test]
    fn capture_gap_larger_than_limit_is_discontinuous() {
        assert_eq!(
            extrapolation_schedule(10, 20, 2, 9),
            Err(PacingError::CaptureGapTooLong)
        );
        assert!(extrapolation_schedule(10, 20, 2, 10).is_ok());
    }

    #[test]
    fn capture_gap_too_short_for_distinct_deadlines_is_rejected() {
        assert_eq!(
            extrapolation_schedule(10, 12, 4, 100),
            Err(PacingError::CaptureGapTooShort)
        );
    }

    #[test]
    fn estimated_next_real_frame_timestamp_overflow_is_rejected() {
        assert_eq!(
            extrapolation_schedule(u64::MAX - 10, u64::MAX - 2, 2, 100),
            Err(PacingError::TimestampOverflow)
        );
    }

    #[test]
    fn huge_intervals_do_not_overflow_the_split_calculation() {
        let gap = u64::MAX / 2;
        let schedule = extrapolation_schedule(0, gap, 4, gap).unwrap();
        assert_eq!(schedule.next_real_estimate_ns, gap * 2);
        let expected = [1u128, 2, 3].map(|i| (gap as u128 + gap as u128 * i / 4) as u64);
        assert_eq!(schedule.generated_deadlines_ns(), &expected);
    }
}

#[derive(Debug, Eq, PartialEq)]
pub(crate) enum PacingError {
    InvalidMultiplier,
    InvalidGapLimit,
    NonIncreasingTimestamp,
    CaptureGapTooShort,
    CaptureGapTooLong,
    TimestampOverflow,
}

#[derive(Debug, Eq, PartialEq)]
pub(crate) struct Schedule {
    pub(crate) next_real_estimate_ns: u64,
    generated: [u64; 3],
    count: usize,
}

impl Schedule {
    pub(crate) fn generated_deadlines_ns(&self) -> &[u64] {
        &self.generated[..self.count]
    }
}

impl std::fmt::Display for PacingError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(match self {
            Self::InvalidMultiplier => "multiplier must be 2, 3 or 4",
            Self::InvalidGapLimit => "maximum capture gap must be positive",
            Self::NonIncreasingTimestamp => "capture timestamps must strictly increase",
            Self::CaptureGapTooShort => "capture gap cannot fit distinct generated deadlines",
            Self::CaptureGapTooLong => "capture gap exceeds the discontinuity limit",
            Self::TimestampOverflow => "estimated next real frame timestamp overflows u64",
        })
    }
}

/// Predict generated-frame deadlines from two consecutive real-frame timestamps
/// in the same monotonic clock domain. This is a timing primitive, not a timer,
/// renderer or evidence of achieved frame rate. A new real frame or stream
/// discontinuity must invalidate outstanding predictions in the future backend.
pub(crate) fn extrapolation_schedule(
    previous_ns: u64,
    current_ns: u64,
    multiplier: u8,
    max_gap_ns: u64,
) -> Result<Schedule, PacingError> {
    if !(2..=4).contains(&multiplier) {
        return Err(PacingError::InvalidMultiplier);
    }
    if max_gap_ns == 0 {
        return Err(PacingError::InvalidGapLimit);
    }
    let gap = current_ns
        .checked_sub(previous_ns)
        .filter(|&gap| gap > 0)
        .ok_or(PacingError::NonIncreasingTimestamp)?;
    if gap > max_gap_ns {
        return Err(PacingError::CaptureGapTooLong);
    }
    if gap < u64::from(multiplier) {
        return Err(PacingError::CaptureGapTooShort);
    }
    let next_real_estimate_ns = current_ns
        .checked_add(gap)
        .ok_or(PacingError::TimestampOverflow)?;
    let count = usize::from(multiplier - 1);
    let mut generated = [0; 3];
    for (i, deadline) in generated[..count].iter_mut().enumerate() {
        // Use u128 for intermediate multiplication. The offset is strictly
        // smaller than gap and therefore fits after the checked_add above.
        let offset = (u128::from(gap) * (i as u128 + 1) / u128::from(multiplier)) as u64;
        *deadline = current_ns + offset;
    }
    Ok(Schedule {
        next_real_estimate_ns,
        generated,
        count,
    })
}
