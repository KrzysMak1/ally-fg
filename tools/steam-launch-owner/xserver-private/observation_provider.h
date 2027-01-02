/* Optional source-only provider for the inspection-only refusal hook. */
#ifndef ALLY_OBSERVATION_PROVIDER_H
#define ALLY_OBSERVATION_PROVIDER_H
#include "ally_private_accept.h"
#include "accepted_observation.h"

struct ally_observation_config {
    pid_t sender_pid; /* explicit same-child trusted initialization */
    struct ally_listener_stamp listener; /* independent real listener lease */
    int control_fd;
    struct axo_identity control_identity; /* independent injected endpoint stamp */
    struct ally_ucred original_creator; /* expected connection-time creator */
};
/* Exactly one attempt per process, on the serialized child control thread.
 * Listener/control descriptors remain caller-owned; provider owns only
 * its newly obtained original creator pidfd and axo's brief duplicate. */
bool ally_private_observation_init(const struct ally_observation_config *config);
bool ally_private_observation_revoke(void);
#endif
