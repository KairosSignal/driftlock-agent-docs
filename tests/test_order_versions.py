import copy
import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


class RevisionTests(unittest.TestCase):
    def test_boundaries(self):
        from driftlock_next.orders import accepts
        self.assertIs(accepts("abc","abc","incorporated"),True)
        for sent, current, state in [("abc","abc","received"),("x","y","incorporated"),
                                     ("","","incorporated"),("a","a","rejected"),("a","a",None)]:
            self.assertIs(accepts(sent,current,state),False)

    def test_chain(self):
        from driftlock_next import orders
        base="c"*64
        log=[]
        v=orders.append(log,base,base,"first",False,"time")
        self.assertEqual(orders.verify(base,log),v)
        with self.assertRaises(ValueError):
            orders.append(log,base,base,"lost",False,"later")
        w=orders.append(log,base,v,"下一条",True,"later")
        self.assertNotEqual(v,w)
        for wrong in [list(reversed(log)),log[1:],log+[log[-1]]]:
            with self.assertRaises(ValueError):
                orders.verify(base,wrong)
        for field,value in [("body","different"),("immediate",True),("version",3),("actor","worker")]:
            broken=copy.deepcopy(log)
            broken[0][field]=value
            with self.assertRaises(ValueError):
                orders.verify(base,broken)
        with self.assertRaises(ValueError):
            orders.verify("a"*64,log)

    def test_native_executor_marker_is_bound_to_one_dispatch(self):
        from driftlock_next.orders import executor_receipt
        rev="a"*64
        token=rev+"."+"b"*32
        for marker in ["INCORPORATED","REJECTED"]:
            self.assertEqual(executor_receipt(rev,token,marker+" "+token+"\nsummary"),marker.lower())
        for text in ["", "INCORPORATED", "INCORPORATED "+token+"x", "RECEIVED "+token,
                     "INCORPORATED "+rev+"."+"c"*32, "prefix\nINCORPORATED "+token,
                     "INCORPORATED "+token+"\nREJECTED "+token]:
            self.assertEqual(executor_receipt(rev,token,text),"missing_receipt")
        for malformed in [None,"",rev,rev+".abc","f"*64+"."+"b"*32]:
            self.assertEqual(executor_receipt(rev,malformed,"INCORPORATED "+str(malformed)),"missing_receipt")
        receipt="INCORPORATED "+token
        self.assertEqual(executor_receipt(rev,token,receipt),"incorporated")
        self.assertEqual(executor_receipt(rev,token,receipt+"\r\nline 1\r\nline 2"),"incorporated")
        self.assertEqual(executor_receipt(rev,token,receipt+"\n"+receipt),"missing_receipt")
        for malformed in ["","bad","a"*63,"x"*64]:
            forged=malformed+"."+"0"*32
            self.assertEqual(executor_receipt(malformed,forged,"INCORPORATED "+forged),"missing_receipt")

    def test_markdown_fields_never_downgrade_to_prose(self):
        from driftlock_next.orders import delivery_fields
        fields={"task_id":"A-1","status":"ready","commit":"a"*40}
        parse=lambda text:delivery_fields(text,tuple(fields))
        self.assertIsNone(parse("Frozen "+fields["commit"]))
        rows="\n".join("- **"+k+"**: "+v for k,v in fields.items())
        vertical="| Field | Value |\n|:---|---:|\n"+"\n".join(
            f"| {k} | {v} |" for k,v in fields.items())
        table="| task_id | status | commit |\n|:---|---:|---|\n| A-1 | ready | "+fields["commit"]+" |"
        for body in [rows,rows.replace("**",chr(96)),vertical,table]:
            self.assertEqual(parse(body),fields)
            for extra in ("\n**status:** blocked","\nstatus: ready","\n|other|bad|","\nResult"):
                with self.assertRaises(ValueError):
                    parse(body+extra)
        for label in ("__task_id__：","*task\\_id*:","| STATUS |","status**:","“status”=",
                      "s\u200btatus","**task_id:**","ＳＴＡＴＵＳ：","**status** |", "task&#95;id:"):
            with self.subTest(label=label),self.assertRaises(ValueError):
                parse("Result "+label+" OTHER\nFrozen "+fields["commit"])

    def test_prose_commits_require_whole_hex_runs_and_normalize_before_deduplication(self):
        from driftlock_next.orders import prose_commits
        first="0123456789abcdef"*2+"89abcdef"
        second="f"*40
        mixed=first[:16].upper()+first[16:]
        self.assertEqual(prose_commits("Frozen "+mixed),{first})
        self.assertEqual(prose_commits(f"{first.upper()} / {mixed} / {first}"),{first})
        self.assertEqual(prose_commits(f"旧（{first}）\n新（{second.upper()}）"),{first,second})
        self.assertEqual(prose_commits("0"*40),{"0"*40})
        for value in ["",first[:39],"F"+first,first+"A","0"+first,first+"0",
                      first+"f"*24,first+second,first[:-1]+"G"]:
            with self.subTest(value=value):
                self.assertEqual(prose_commits(value),set())
