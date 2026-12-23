import http.server,json,pathlib,time
class H(http.server.BaseHTTPRequestHandler):
 def log_message(self,*_):pass
 def do_POST(self):
  req=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0'))));pathlib.Path('/fixture/direct-provider-calls.txt').open('a').write(req.get('model','')+'\n')
  self.send_response(200);self.send_header('content-type','text/event-stream');self.end_headers()
  rid='resp_fixture'; mid='msg_fixture';part={'type':'output_text','text':'independent fixture success','annotations':[]};item={'id':mid,'type':'message','role':'assistant','status':'completed','content':[part]}
  def resp(output,status):return {'id':rid,'object':'response','created_at':int(time.time()),'status':status,'model':req.get('model'),'output':output,'parallel_tool_calls':True,'usage':{'input_tokens':1,'output_tokens':1,'total_tokens':2,'input_tokens_details':{'cached_tokens':0},'output_tokens_details':{'reasoning_tokens':0}},'error':None,'incomplete_details':None}
  def send(t,**kw):self.wfile.write(('data: '+json.dumps(dict(type=t,**kw))+'\n\n').encode());self.wfile.flush()
  send('response.created',response=resp([],'in_progress'));send('response.output_item.added',output_index=0,item=item);send('response.output_text.delta',item_id=mid,output_index=0,content_index=0,delta=part['text']);send('response.output_item.done',output_index=0,item=item);send('response.completed',response=resp([item],'completed'))
http.server.ThreadingHTTPServer(('127.0.0.1',19880),H).serve_forever()
