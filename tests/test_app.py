import os
import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from backend import app as appmod

class AppTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        appmod.DB=Path(self.temp.name)/"test.sqlite3"
        self.ctx=TestClient(appmod.app)
        self.client=self.ctx.__enter__()
        self.addCleanup(self.ctx.__exit__,None,None,None)
        self.addCleanup(self.temp.cleanup)
        self.month=appmod.month_now()
    def login(self,role="admin"):
        r=self.client.post("/api/login",json={"username":role,"password":appmod.SECRET})
        self.assertEqual(r.status_code,200,r.text)
        self.csrf={"X-CSRF-Token":r.json()["csrf"]}
        return r.json()
    def write(self,method,path,body=None,expected=200):
        r=self.client.request(method,path,json=body,headers=self.csrf)
        self.assertEqual(r.status_code,expected,r.text)
        return r.json()
    def test_auth_and_permissions(self):
        self.assertEqual(self.client.get("/api/employees").status_code,401)
        self.assertEqual(self.client.get("/").status_code,200)
        self.assertEqual(self.client.get("/assets/app.js").status_code,200)
        self.assertEqual(self.client.get("/api/health").json()["ok"],True)
        self.login("dolgozo")
        self.assertEqual(self.client.get("/api/schedule",params={"month":self.month}).json()["assignments"],[])
        self.write("POST","/api/positions",{"name":"Teszt","capacity":1},403)
        self.assertEqual(self.client.post("/api/logout").status_code,403)
        self.write("POST","/api/logout")
        self.assertEqual(self.client.get("/api/session").status_code,401)
    def test_schedule_constraints_and_publish(self):
        self.login()
        a={"day":self.month+"-15","employee_id":1,"position_id":1,"shift":"N"}
        rid=self.write("POST","/api/assignments",a,201)["id"]
        self.write("POST","/api/assignments",a,409)
        self.write("POST","/api/assignments",{**a,"employee_id":4},409)
        self.write("PUT","/api/months/"+self.month,{"published":True})
        self.write("DELETE","/api/assignments/"+str(rid),expected=409)
        self.login("dolgozo")
        self.assertTrue(self.client.get("/api/schedule",params={"month":self.month}).json()["assignments"])
        self.login()
        self.write("PUT","/api/months/"+self.month,{"published":False})
        self.write("DELETE","/api/assignments/"+str(rid))
    def test_requests_and_absence_conflict(self):
        self.login("dolgozo")
        req=self.write("POST","/api/requests",{"kind":"absence","day":self.month+"-19","end_day":self.month+"-20"},201)
        self.write("PUT","/api/requests/"+str(req["id"]),{"status":"approved"},403)
        self.login()
        self.write("PUT","/api/requests/"+str(req["id"]),{"status":"approved"})
        self.write("POST","/api/assignments",{"day":self.month+"-19","employee_id":1,"position_id":1,"shift":"N"},409)
        self.login("dolgozo")
        self.assertTrue(any("Kérelem" in x["text"] for x in self.client.get("/api/notifications").json()))
        self.write("POST","/api/notifications/read")
        self.assertTrue(all(x["read"] for x in self.client.get("/api/notifications").json()))
    def test_employee_preferences_and_document(self):
        self.login()
        i=self.write("POST","/api/employees",{"name":"Teszt új","job":"Ápoló","monthly_hours":140,"positions":[1]},201)["id"]
        self.write("PUT","/api/employees/"+str(i),{"name":"Teszt módosított","job":"Ápoló","monthly_hours":140,"positions":[1],"active":False})
        did=self.write("POST","/api/documents",{"title":"Teszt","body":"Kitalált tartalom"},201)["id"]
        self.login("dolgozo")
        self.write("POST","/api/documents/"+str(did)+"/ack")
        self.assertTrue(next(x for x in self.client.get("/api/documents").json() if x["id"]==did)["acknowledged"])
        self.write("PUT","/api/preferences/"+self.month,{"overtime":True,"max_hours":12})
        self.assertEqual(self.client.get("/api/preferences/"+self.month).json()["max_hours"],12)
        self.write("POST","/api/evaluations",{"employee_id":2,"month":self.month,"score":3},403)
        self.write("POST","/api/evaluations",{"employee_id":1,"month":self.month,"score":4})
    def test_generator_preview_and_apply(self):
        self.login()
        payload={"month":self.month,"position_id":2,"shift":"N","first_day":12,"last_day":14,"per_day":1,"preview":True}
        initial=len(self.client.get("/api/schedule",params={"month":self.month}).json()["assignments"])
        preview=self.write("POST","/api/schedule/generate",payload)
        self.assertEqual(preview["created"],3)
        self.assertEqual(len(self.client.get("/api/schedule",params={"month":self.month}).json()["assignments"]),initial)
        result=self.write("POST","/api/schedule/generate",{**payload,"preview":False})
        self.assertEqual(result["created"],3)
        self.assertEqual(len(self.client.get("/api/schedule",params={"month":self.month}).json()["assignments"]),initial+3)
    def test_offer_claim_transaction(self):
        self.login()
        A={"day":self.month+"-23","employee_id":3,"position_id":1,"shift":"N"}
        aid=self.write("POST","/api/assignments",A,201)["id"]
        rid=self.write("POST","/api/requests",{"kind":"offer","day":A["day"],"assignment_id":aid},201)["id"]
        self.login("dolgozo")
        self.write("POST","/api/offers/"+str(rid)+"/claim")
        self.login()
        assigned=self.client.get("/api/schedule",params={"month":self.month}).json()["assignments"]
        self.assertTrue(any(a["day"]==A["day"] and a["employee_id"]==1 for a in assigned))
        self.assertFalse(any(a["id"]==aid and a["employee_id"]==3 for a in assigned))
    def test_strict_dates_and_month_state(self):
        self.login()
        compact=self.month.replace("-","")+"20"
        self.write("POST","/api/assignments",{"day":compact,"employee_id":5,"position_id":1,"shift":"N"},422)
        self.assertEqual(self.client.get("/api/schedule",params={"month":self.month.replace("-","")}).status_code,422)
        self.write("PUT","/api/months/"+self.month,{"published":False,"deadline":self.month+"-28"})
        self.write("PUT","/api/months/"+self.month,{"published":True})
        self.assertEqual(self.client.get("/api/schedule",params={"month":self.month}).json()["month"]["deadline"],self.month+"-28")
        self.write("PUT","/api/months/"+self.month,{"published":True})
        self.login("dolgozo")
        self.assertEqual(sum("Publikálták" in x["text"] for x in self.client.get("/api/notifications").json()),1)
    def test_request_assignment_validation(self):
        self.login("dolgozo")
        self.write("POST","/api/requests",{"kind":"absence","day":self.month+"-25","assignment_id":99999},201)
        mine=self.client.get("/api/my-assignments",params={"month":self.month}).json()
        self.assertTrue(mine)
        a=mine[0]
        rid=self.write("POST","/api/requests",{"kind":"offer","day":a["day"],"assignment_id":a["id"]},201)["id"]
        self.write("POST","/api/requests",{"kind":"offer","day":a["day"],"assignment_id":a["id"]},409)
        self.login()
        self.write("DELETE","/api/assignments/"+str(a["id"]))
        self.login("dolgozo")
        self.assertEqual(next(r for r in self.client.get("/api/requests").json() if r["id"]==rid)["status"],"cancelled")
if __name__=="__main__": unittest.main()
