"""Cloud and teacher answer-key behavior; all model traffic is injected."""
import json
from io import BytesIO
import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import SecretStr
from app.main import app, store
from app.config import settings
from app.models import CloudModels, ModelUnavailable
from app.schemas import Verification
from app.pipeline import EvaluationPipeline
from test_workflow import client_for, EXAM, image_bytes, TestModels


def draft_exam(client):
    return client.post('/api/exams', json={**EXAM, 'questions': [{k:v for k,v in EXAM['questions'][0].items() if k not in {'reference','rubric'}}]}).json()


def key_entry():
    return {k:EXAM['questions'][0][k] for k in ('number','reference','rubric')}


def test_teacher_key_crud_validation_revision_and_lock():
    owner=client_for('key-owner@example.com')
    other=client_for('key-other@example.com')
    exam=draft_exam(owner)
    url=f"/api/exams/{exam['id']}/answer-key"
    original=owner.get(url).json()
    assert original['entries']==[]
    assert other.get(url).status_code==404
    assert other.put(url,json={**original,'entries':[key_entry()]}).status_code==404
    assert other.delete(url).status_code==404
    upload=f"/api/exams/{exam['id']}/sheets"
    assert owner.post(upload,files=[('files',('scan.png',image_bytes(),'image/png'))]).status_code==409
    invalid={**key_entry(),'rubric':[{'description':'Some criteria','marks':6}]}
    assert owner.put(url,json={**original,'entries':[invalid]}).status_code==422
    assert owner.put(url,json={**original,'entries':[key_entry(),key_entry()]}).status_code==422
    assert owner.put(url,json={**original,'entries':[{**key_entry(),'number':'99'}]}).status_code==422
    saved=owner.put(url,json={**original,'entries':[key_entry()]}).json()
    assert len(saved['entries'])==1
    assert owner.put(url,json=original).status_code==409
    modified={**key_entry(),'reference':'Data and methods grouped within a class.'}
    updated=owner.put(url,json={**saved,'entries':[modified]}).json()
    assert updated['entries'][0]['reference']==modified['reference']
    assert owner.delete(url).json()['entries']==[]
    empty=owner.get(url).json()
    assert owner.put(url,json={**empty,'entries':[key_entry()]}).status_code==200
    assert owner.post(upload,files=[('files',('scan.png',image_bytes(),'image/png'))]).status_code==201
    assert owner.put(url,json=owner.get(url).json()).status_code==409
    assert owner.delete(url).status_code==409
    assert owner.post(url+'/generate').status_code==409


def test_generated_keys_are_validated_drafts_and_cannot_be_read_by_other_teachers(monkeypatch):
    import app.main as application
    owner=client_for('generation@example.com');other=client_for('no-generation@example.com')
    exam=draft_exam(owner);url=f"/api/exams/{exam['id']}/answer-key"
    calls=[]
    def generate(q,subject,class_name):
        calls.append(q['number'])
        return {**q,**key_entry()}
    monkeypatch.setattr(application.models,'generate_answer',generate)
    assert other.post(url+'/generate').status_code==404
    generated=owner.post(url+'/generate')
    assert generated.status_code==200
    assert calls==['1']
    assert generated.json()['entries']==[key_entry()]
    assert owner.get(url).json()['entries']==[]
    assert owner.put(url,json=generated.json()).status_code==200


def test_question_paper_import_is_a_reviewable_draft(monkeypatch):
    import app.main as application
    owner=client_for('paper-import@example.com');other=client_for('other-import@example.com')
    exam=draft_exam(owner);url=f"/api/exams/{exam['id']}"
    asset=owner.post(url+'/assets',files={'file':('questions.png',image_bytes(),'image/png')},data={'kind':'question_paper'}).json()
    questions=[{'number':'2','text':'Explain inheritance.','max_marks':10}]
    monkeypatch.setattr(application.models,'import_paper',lambda path:questions)
    assert other.post(url+'/questions/import',json={'asset_id':asset['id']}).status_code==404
    imported=owner.post(url+'/questions/import',json={'asset_id':asset['id']})
    assert imported.status_code==200
    assert imported.json()['questions'][0]['number']=='2'
    assert owner.get(url).json()['questions'][0]['number']=='1'
    assert owner.post(url+'/questions/import',json={'asset_id':'missing'}).status_code==404


def test_cloud_adapter_sends_server_key_schema_and_media_without_exposing_key(monkeypatch):
    monkeypatch.setattr(settings,'gemini_api_key',SecretStr('test-only-secret'))
    seen=[]
    def handler(request):
        seen.append(request)
        return httpx.Response(200,json={'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':json.dumps({'verdict':'accept','issues':[]})}]}}]})
    client_type=httpx.Client
    monkeypatch.setattr('app.models.httpx.Client',lambda **kw:client_type(transport=httpx.MockTransport(handler),**kw))
    model=CloudModels()
    assert model.ask('Verifier',{'student_answer':'untrusted text'},Verification)['verdict']=='accept'
    request=seen[0];body=json.loads(request.content)
    assert request.url.host=='generativelanguage.googleapis.com'
    assert request.headers['x-goog-api-key']=='test-only-secret'
    assert 'test-only-secret' not in str(request.url)
    assert 'responseJsonSchema' in body['generationConfig']
    assert 'untrusted data' in body['systemInstruction']['parts'][0]['text']
    assert 'test-only-secret' not in json.dumps(model.status())


@pytest.mark.parametrize('status,message',[(403,'access'),(429,'quota'),(503,'temporarily')])
def test_cloud_errors_are_actionable_and_do_not_leak_provider_body(monkeypatch,status,message):
    monkeypatch.setattr(settings,'gemini_api_key',SecretStr('private-test-key'))
    client_type=httpx.Client
    def handler(request):return httpx.Response(status,json={'error':{'message':'private-test-key'}})
    monkeypatch.setattr('app.models.httpx.Client',lambda **kw:client_type(transport=httpx.MockTransport(handler),**kw))
    with pytest.raises(ModelUnavailable,match=message) as exc:
        CloudModels().ask('Check',{},Verification)
    assert 'private-test-key' not in str(exc.value)


def test_missing_cloud_key_fails_without_request(monkeypatch):
    monkeypatch.setattr(settings,'gemini_api_key',SecretStr(''))
    with pytest.raises(ModelUnavailable,match='GEMINI_API_KEY'):
        CloudModels().ask('Check',{},Verification)
    assert CloudModels().status()['configured'] is False


def test_incomplete_cloud_response_is_not_graded(monkeypatch):
    monkeypatch.setattr(settings,'gemini_api_key',SecretStr('test-key'))
    client_type=httpx.Client
    monkeypatch.setattr('app.models.httpx.Client',lambda **kw:client_type(transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'candidates':[{'finishReason':'MAX_TOKENS'}]})),**kw))
    with pytest.raises(ModelUnavailable,match='complete response'):
        CloudModels().ask('Check',{},Verification)


def test_cloud_page_transcription_is_used_and_uncertainty_pauses_marks(tmp_path):
    page=tmp_path/'page.png';page.write_bytes(image_bytes())
    class PageModels(TestModels):
        def recognize_page(self,path,enhanced=False):
            return [{'text':'Q1. data and methods in a class','confidence':.99,'truncated':False}]
    state=EvaluationPipeline(PageModels()).run({'id':'cloud','path':str(page),'pages':[str(page)]},EXAM)
    assert state['status']=='awaiting_approval'
    assert state['evaluations'][0]['marks']==5
    assert state['lines'][0]['page']==1
    class Unclear(PageModels):
        def recognize_page(self,path,enhanced=False):
            return [{'text':'[unreadable]','confidence':.2,'truncated':False}]
    state=EvaluationPipeline(Unclear()).run({'id':'unclear-cloud','path':str(page),'pages':[str(page)]},EXAM)
    assert state['status']=='needs_review'
    assert state['attempt']==2
    assert state['evaluations']==[]


def test_cloud_page_adapter_attaches_real_image_bytes(monkeypatch,tmp_path):
    path=tmp_path/'scan.png';Image.new('RGB',(50,50),'white').save(path)
    captured=[]
    def generate(role,payload,schema,media=None):
        captured.extend(media)
        return {'lines':[{'text':'Q1. Answer','confidence':.95,'truncated':False}]}
    adapter=CloudModels();monkeypatch.setattr(adapter,'_generate',generate)
    assert adapter.recognize_page(str(path))[0]['text']=='Q1. Answer'
    assert captured[0]['inlineData']['mimeType']=='image/jpeg'
    assert len(captured[0]['inlineData']['data'])>100


def test_exam_change_during_upload_is_rejected_and_file_cleaned(monkeypatch):
    import app.main as application
    owner=client_for('upload-revision@example.com')
    exam=owner.post('/api/exams',json=EXAM).json()
    original=application.save_upload
    paths=[]
    async def changed_upload(file,folder):
        path=await original(file,folder)
        paths.append(path)
        saved=store.get('exams',exam['id'])
        store.save('exams',{**saved,'title':'Changed during upload'})
        return path
    monkeypatch.setattr(application,'save_upload',changed_upload)
    response=owner.post(f"/api/exams/{exam['id']}/sheets",files=[('files',('scan.png',image_bytes(),'image/png'))])
    assert response.status_code==409
    assert owner.get(f"/api/sheets?exam_id={exam['id']}").json()==[]
    assert paths and all(not path.exists() for path in paths)
