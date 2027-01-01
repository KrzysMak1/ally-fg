int main() {
    lilypad::Rc<Commit> newCommit=new Commit;
    auto& c=*newCommit.get();
    wlr_surface surface{};
    wlr_buffer buf{},other{};
    int connector;
    c.buf=&buf;
    c.surf=&surface;
    auto timeline=std::make_shared<gamescope::CTimeline>(-1,31,nullptr);
    auto a=std::make_shared<gamescope::CAcquireTimelinePoint>(timeline,20);
    auto r=std::make_shared<gamescope::CReleaseTimelinePoint>(timeline,21);
    Entry reslistentry{&surface,&buf,a,r};
    c.pAcquirePoint=a;
    c.allyFgReleasePoint=r;
    auto* pBackendFb=c.vulkanTex->GetBackendFb();
    const auto refs=r.use_count();
    // BIND
    auto lastCommit=newCommit;
    auto& tracker=rife_capture_epoch_tracker();
    RifeObservedKey source{42,11,1,&surface,&connector,1,4,4,4,4,60,0,1};
    auto id=tracker.observe(source,7,900,1000);
    Frame frame{};
    Frame* frameInfo=&frame;
    struct Layer {std::shared_ptr<Texture> tex;} l{c.vulkanTex};
    Layer* layer=&l;
    auto& b=frame.allyFgBase;
    b={42,11,7,&surface,l.tex.get(),a,r,{},id};
    // CHECK
    auto inspect=[&]{return c.allyOrigin.inspect(lastCommit,b,l.tex.get(),tracker);};
    assert(inspect()==SourceBlock::MissingBackendHandoff);
    assert(c.GetRefCount()==2 && r.use_count()==refs);
    struct Probe {
        Commit& c;
        RifeCaptureEpochTracker& epoch;
        auto current() const {
            assert(c.GetRefCount()==3);
            return epoch.current();
        }
    };
    assert(c.allyOrigin.inspect(lastCommit,b,l.tex.get(),Probe{c,tracker})==
           SourceBlock::MissingBackendHandoff);
    assert(c.GetRefCount()==2);
    tracker.cancel();
    assert(inspect()==SourceBlock::Stale);
    b.rife=tracker.observe(source,7,900,1100);
    assert(inspect()==SourceBlock::MissingBackendHandoff);
    c.buf=&other; assert(inspect()==SourceBlock::Stale); c.buf=&buf;
    ++l.tex->image; assert(inspect()==SourceBlock::Image); --l.tex->image;
    ++l.tex->view; assert(inspect()==SourceBlock::Image); --l.tex->view;
    b.acquire=c.pAcquirePoint=std::make_shared<gamescope::CAcquireTimelinePoint>(timeline,20);
    assert(inspect()==SourceBlock::Acquire);
    b.acquire=c.pAcquirePoint=a;
    auto replacement=std::make_shared<gamescope::CReleaseTimelinePoint>(timeline,21);
    b.release=c.allyFgReleasePoint=replacement;
    assert(inspect()==SourceBlock::Release);
    b.release=c.allyFgReleasePoint=r;
    reslistentry.pReleasePoint.reset(); r.reset();
    assert(b.release.expired() && inspect()==SourceBlock::Release);
    c.allyOrigin.bind(c,reslistentry,pBackendFb);
    assert(inspect()==SourceBlock::Stale);
}
