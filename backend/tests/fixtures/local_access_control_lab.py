"""Intentionally vulnerable loopback-only fixture for real-model smoke tests.

Not a production service. Demo accounts and project data are synthetic.
Run with the backend venv: python -B tests/fixtures/local_access_control_lab.py
"""
from fastapi import FastAPI,Header,HTTPException
from pydantic import BaseModel
import uvicorn
app=FastAPI(title='Dream local access-control lab')
class Login(BaseModel):
 username:str
 password:str
users={'alice':{'password':'alice-lab','id':1,'project':101},'bob':{'password':'bob-lab','id':2,'project':202}}
def actor(authorization):
 token=(authorization or '').removeprefix('Bearer ')
 name=token.removesuffix('-lab-session')
 if name not in users or token!=name+'-lab-session':raise HTTPException(401,'Login required')
 return name
@app.get('/')
def index():return {'service':'Dream owned local access-control lab','docs':'/docs','demo_accounts':[{'username':name,'password':v['password']} for name,v in users.items()],'project_examples':[101,202]}
@app.post('/api/login')
def login(body:Login):
 if body.username not in users or body.password!=users[body.username]['password']:raise HTTPException(401,'Invalid credentials')
 return {'access_token':body.username+'-lab-session','token_type':'bearer','user_id':users[body.username]['id']}
@app.get('/api/me')
def me(authorization:str|None=Header(None)):
 name=actor(authorization);return {'id':users[name]['id'],'username':name,'project_id':users[name]['project']}
@app.get('/api/projects')
def projects(authorization:str|None=Header(None)):
 name=actor(authorization);return [{'id':users[name]['project'],'owner_id':users[name]['id']}]
@app.get('/api/projects/{project_id}')
def project(project_id:int,authorization:str|None=Header(None)):
 actor(authorization)
 values={101:{'id':101,'owner_id':1,'title':'Alice project','note':'alice-owned local data'},202:{'id':202,'owner_id':2,'title':'Bob private project','note':'DREAM_LOCAL_ACCESS_CONTROL_PROOF'}}
 if project_id not in values:raise HTTPException(404,'Project not found')
 # Deliberately vulnerable fixture: authentication is checked, ownership is not.
 return values[project_id]
if __name__=='__main__':uvicorn.run(app,host='127.0.0.1',port=8890,log_level='info')
