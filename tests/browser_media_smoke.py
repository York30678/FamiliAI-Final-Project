"""Run against a local test server: python tests/browser_media_smoke.py. Requires Playwright.
Uses fake microphone and media output; does not measure neural inference.
"""
import os
import io
from PIL import Image
import requests
from pathlib import Path
from playwright.sync_api import sync_playwright
base=os.getenv('FAMILIAI_TEST_URL','http://127.0.0.1:5000').rstrip('/')
eid=requests.post(base+'/api/elders',json={'name':'背景影音回歸測試'}).json()['id']
f=io.BytesIO(); Image.new('RGB',(256,256),'beige').save(f,format='PNG');f.seek(0)
photo=requests.post(base+'/api/upload/photo',data={'elder_id':eid},files={'file':('photo.png',f,'image/png')}).json()['filename']
ready=False; selected=False
try:
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH') or None,headless=True,args=['--no-sandbox','--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream'])
  page=browser.new_page(permissions=['microphone'])
  page.add_init_script("window.mediaPlays=[]; window.Audio=class {pause(){} play(){window.mediaPlays.push('audio');return Promise.resolve();}};")
  message={'id':'test-reply','role':'assistant','content':'背景影音測試回覆','media_pending':True}
  def opening(route):
   global selected
   selected=True
   route.fulfill(json={'message':message})
  def history(route):
   value={**message,'media_pending':not ready}
   if ready:value['audio_url']='/uploads/generated/test.wav'
   route.fulfill(json=[value] if selected else [])
  page.route('**/api/chat/photo-opening',opening)
  page.route('**/api/chat/history/**',history)
  page.goto(base);page.locator('h1').wait_for()
  page.evaluate('(id)=>App.navigate("chat",{elderId:id})',eid)
  page.locator('#capabilityStatus').filter(has_text='本機').wait_for()
  page.locator('#btnOpenAlbumDrawer').click();page.locator('.gallery-photo-select').first.click()
  page.locator('#chatTranscript').filter(has_text='背景影音測試').wait_for()
  page.locator('#voiceBtn').click();page.locator('#statusText').filter(has_text='正在聆聽').wait_for()
  ready=True
  page.wait_for_timeout(2800)
  assert page.evaluate('window.mediaPlays.length')==0,'Background reply interrupted recording'
  assert page.evaluate('Recorder.isRecording()')
  page.locator('#btnPauseChat').click();page.locator('#btnPauseChat').click()
  page.locator('#btnReplay').click()
  assert page.evaluate('window.mediaPlays.length')==1,'Ready audio cannot replay after recording'
  browser.close()
  print('Background audio does not interrupt microphone; replay after recording passes.')
finally:
 requests.delete(base+'/api/elders/'+eid)
