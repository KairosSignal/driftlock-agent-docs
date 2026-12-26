-------------------------- MODULE Coordination --------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Jobs
VARIABLES phase, rev, sent, accepted, used
vars == <<phase, rev, sent, accepted, used>>
Reviewers == { j \in Jobs : phase[j] = "review" }
Init == /\ phase = [j \in Jobs |-> "idle"]
        /\ rev = [j \in Jobs |-> 1]
        /\ sent = [j \in Jobs |-> 0]
        /\ accepted = [j \in Jobs |-> 0]
        /\ used = [j \in Jobs |-> 0]

Start(j) == /\ phase[j] = "idle" /\ used[j] < 2
            /\ phase' = [phase EXCEPT ![j] = "work"]
            /\ sent' = [sent EXCEPT ![j] = rev[j]]
            /\ used' = [used EXCEPT ![j] = @ + 1]
            /\ UNCHANGED <<rev, accepted>>
Claim(j) == /\ phase[j] = "work" /\ sent[j] = rev[j] /\ Reviewers = {}
            /\ phase' = [phase EXCEPT ![j] = "review"]
            /\ UNCHANGED <<rev, sent, accepted, used>>
Amend(j) == /\ rev[j] < 2 /\ phase[j] \notin {"done","stop"}
            /\ rev' = [rev EXCEPT ![j] = @ + 1]
            /\ UNCHANGED <<phase, sent, accepted, used>>
Finish(j) == /\ phase[j] = "review" /\ sent[j] = rev[j]
             /\ accepted' = [accepted EXCEPT ![j] = sent[j]]
             /\ phase' = [phase EXCEPT ![j] = "done"]
             /\ UNCHANGED <<rev, sent, used>>
Quiesce(j) == /\ phase[j] \in {"work","review"}
              /\ phase' = [phase EXCEPT ![j] = "idle"]
              /\ UNCHANGED <<rev, sent, accepted, used>>
Stop(j) == /\ phase[j] \notin {"done","stop"}
           /\ phase' = [phase EXCEPT ![j] = "stop"]
           /\ UNCHANGED <<rev, sent, accepted, used>>
Next == \E j \in Jobs : Start(j) \/ Claim(j) \/ Amend(j) \/ Finish(j) \/ Quiesce(j) \/ Stop(j)
Safe == /\ Cardinality(Reviewers) <= 1
        /\ \A j \in Jobs : accepted[j] \in {0,rev[j]} /\ used[j] <= 2
NoReset == [][\A j \in Jobs : used'[j] >= used[j]]_vars
Spec == Init /\ [][Next]_vars
=============================================================================
