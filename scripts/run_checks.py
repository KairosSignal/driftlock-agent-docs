#!/usr/bin/env python3
"""Run a trusted deterministic suite explicitly, separately from read-only doctor."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from driftlock_next import checks
from driftlock_next.common import GovernanceError, read_json

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root")
    parser.add_argument("config")
    parser.add_argument("--evidence",help="private external directory, omit to preview")
    args = parser.parse_args()
    try:
        conf = read_json(args.config)
        view = (checks.run(args.root,conf,args.evidence) if args.evidence
                else checks.select(conf["layers"],conf["risk"]))
        print(json.dumps(view,sort_keys=True,indent=2))
        sys.exit(0 if view.get("ok",True) else 1)
    except (KeyError,TypeError,AttributeError,ValueError,OSError,GovernanceError) as exc:
        print(json.dumps({"error":str(exc)}))
        sys.exit(2)
