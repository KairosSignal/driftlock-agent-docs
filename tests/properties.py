"""Optional pytest + Hypothesis suites. No dependency during stdlib discovery."""
import os
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from hypothesis import given, settings, strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule
from driftlock_next import impact, orders, policy
from driftlock_next.common import sha

N = int(os.environ.get("DRIFTLOCK_INTENSITY","50"))
bounded = settings(max_examples=N,derandomize=True,deadline=None,database=None)


@bounded
@given(st.integers(0,4),st.booleans(),st.sampled_from(policy.CHOICES["tests"]),
       st.integers(1,100),st.integers(1,100))
def test_risk_and_policy(level,unknown,requested,cap,wanted):
    resolved = policy.resolve([("global",{"parallel":1}),("task",dict(tests=requested,parallel=wanted))],
                              {"parallel":cap})
    assert resolved["values"]["parallel"]==min(cap,wanted)
    risk=policy.risks(level,resolved["values"],unknown)
    assert risk["tests"] in ("basic","targeted","regression")
    if unknown or level>=3 or requested=="regression":
        assert risk["tests"]=="regression"
    view=policy.decisions(dict(actions=policy.ACTIONS,deny=["review","develop"]),resolved,{}, {})
    assert all(view[k]["state"]=="blocked" for k in ("develop","review","merge","deploy"))


@bounded
@given(st.sets(st.sampled_from(sorted(impact.INPUTS))),st.booleans(),st.booleans(),
       st.booleans(),st.booleans(),st.booleans())
def test_reuse(fields,unknown,independent,other,corrupt,skipped):
    inputs=dict.fromkeys(impact.INPUTS,"ok")
    current=dict(inputs,**dict.fromkeys(fields,"different"))
    record=dict(kind="test",candidate="a"*40,inputs=inputs,inputs_sha256=policy.fingerprint(inputs),
                independent=independent,executor="test",exit=0,passed=1,failed=0,skipped=int(skipped),
                valid=True,sha256=sha("original"))
    reuse=impact.reuse(current,record,"altered" if corrupt else "original",
                       ("b" if other else "a")*40,unknown=unknown)
    assert reuse["reusable"] == (not (fields or unknown or corrupt or skipped) and (not other or independent))


class History(RuleBasedStateMachine):
    def __init__(self):
        super().__init__()
        self.base=self.head="c"*64
        self.log=[]
        self.sent=None
        self.accepted=None

    @rule(body=st.text(min_size=1,max_size=64).filter(lambda s:s.strip()), stop=st.booleans())
    def update(self,body,stop):
        self.head=orders.append(self.log,self.base,self.head,body,stop,"owner-time")
        self.accepted=None

    @rule()
    def dispatch(self):
        self.sent=self.head

    @rule(state=st.sampled_from(["rejected","received","incorporated"]))
    def receive(self,state):
        if orders.accepts(self.sent,self.head,state):
            assert self.sent==self.head and state=="incorporated"
            self.accepted=self.sent

    @invariant()
    def audit(self):
        assert self.head==orders.verify(self.base,self.log)
        assert self.accepted in (None,self.head)


TestHistory=History.TestCase
TestHistory.settings=bounded


@bounded
@given(st.binary(min_size=32,max_size=32),st.binary(min_size=16,max_size=16),
       st.booleans(),st.booleans(),st.booleans())
def test_dispatch_receipt(version,attempt,wrong_version,wrong_attempt,rejected):
    digest=version.hex()
    token=digest+"."+attempt.hex()
    claimed=(sha(version) if wrong_version else digest)+"."+(sha(attempt)[:32] if wrong_attempt else attempt.hex())
    label="REJECTED" if rejected else "INCORPORATED"
    expected=label.lower() if claimed==token else "missing_receipt"
    assert orders.executor_receipt(digest,token,label+" "+claimed+"\nresult")==expected


@bounded
@given(st.sampled_from(["task_id","unit_stage","candidate_worktree","candidate_commit","status"]),
       st.sampled_from(["","**","__","*","~~",chr(96)]),st.booleans(),
       st.sampled_from([":","：","="," | "]),st.booleans())
def test_mixed_delivery_never_becomes_prose(key,mark,escape,separator,upper):
    names=("task_id","unit_stage","candidate_worktree","candidate_commit","status")
    label=key.upper() if upper else key
    if escape:
        label=label.replace("_",chr(92)+"_")
    text=mark+label+mark+separator+" other\nFrozen "+"a"*40
    try:
        orders.delivery_fields(text,names)
    except ValueError:
        return
    raise AssertionError("mixed fields treated as prose")


@bounded
@given(st.binary(min_size=20,max_size=20),st.integers(0,(1<<40)-1),
       st.integers(0,39),st.sampled_from(["\n"," / "," → ",",","\r\n"]))
def test_prose_commit_identity(raw,mask,position,separator):
    commit=raw.hex()
    display="".join(c.upper() if mask & (1<<i) else c for i,c in enumerate(commit))
    other=display[:position]+("F" if commit[position]!="f" else "A")+display[position+1:]
    assert orders.prose_commits(commit+separator+display)=={commit}
    assert orders.prose_commits(commit+separator+other)=={commit,other.lower()}
    assert orders.prose_commits("B"+display+separator+display+"9")==set()
