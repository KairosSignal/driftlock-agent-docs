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
