'use strict';
(function(){
  const editor=()=>window.dungeonBoardEditor;
  const node=(tag,cls,text)=>{const item=document.createElement(tag);if(cls)item.className=cls;if(text!==undefined)item.textContent=String(text);return item;};
  const button=(label,action)=>{const item=node('button','',label);item.type='button';item.onclick=action;return item;};
  const roomLabel=id=>editor().getMap()?.rooms.find(room=>room.id===id)?.label||id;
  const sessions=new Map();let openedRoom=null;
  async function api(path,data){
    const response=await fetch(path,data?{method:'POST',headers:{'Content-Type':'application/json','X-Dungeon-Request':'1'},body:JSON.stringify(data)}:{});
    let result;try{result=await response.json();}catch(error){throw Error(`Room test response could not be read (${response.status}).`);}
    if(!response.ok)throw Error(result.error||`Room test request failed (${response.status}).`);return result;
  }
  const active=s=>Boolean(s.request?.job_id)&&(!s.job||['QUEUED','RUNNING','PAUSE_REQUESTED','PAUSED'].includes(s.job.status));
  function lock(s,busy=s.busy){s.busy=busy;for(const item of s.body.querySelectorAll('[data-test-edit]'))item.disabled=busy||active(s);}
  function error(s,message){s.error.textContent=message||'';s.error.hidden=!message;}
  function resetRequest(s){clearTimeout(s.timer);s.request=null;s.job=null;s.results.replaceChildren();s.trace.replaceChildren();s.status.textContent='Selection or inputs changed · this test is unverified.';}
  function reportState(row){
    if(row?.state==='SMOKE_PASSED')return 'Current version · smoke test passed';
    if(row?.state==='REPORT_INVALID')return 'Report invalid · normal use held';
    if(row?.state==='UNTESTED')return 'Current version needs a smoke test';
    return 'Smoke-test status not returned';
  }
  function receiptPaths(parent,title,hashes){
    const paths=Object.keys(hashes||{}),line=node('p','room-report-files');
    line.append(node('strong','',title+': '));
    if(!paths.length)line.append(document.createTextNode('None recorded'));
    for(const [index,path] of paths.entries()){const name=node('span','',path.split('/').pop());name.title=path;if(index)line.append(', ');line.append(name);}
    parent.append(line);
  }
  function reportCard(report,row){
    const card=node('article','room-smoke-report');card.dataset.reportId=report.report_id;
    const current=row?.state==='SMOKE_PASSED'&&row.version_id===report.version_id;
    card.append(node('h4','',report.label||row?.label||report.room_id),node('p','room-report-state',current?'Current version · smoke test passed':'Recorded smoke test · current-version eligibility not established here'));
    const executor=report.executor||{},implementation=executor.kind==='station'?`Script · ${executor.station_id}`:executor.kind==='model'?`Model · ${(executor.observed_models||[]).join(', ')||executor.alias||'recorded route'}`:'Recorded implementation';
    card.append(node('p','room-report-meta',`${implementation} · version ${String(report.version_id).slice(0,12)}`));
    receiptPaths(card,'Inputs',report.input_hashes);receiptPaths(card,'Actual outputs',report.output_hashes);
    card.append(node('p','room-report-gates',report.gate_exit_code===0?'Configured gates passed · exit 0':report.gate_exit_code!==undefined?`Gate exit: ${report.gate_exit_code}`:'Gate outcome not returned'));
    const limitations=report.limitations||[];
    card.append(node('p','room-report-limit',limitations[0]||'This is a smoke test for the recorded input and room version, not a general task-quality assessment.'));
    const details=node('details','room-report-receipt');details.append(node('summary','','Version and receipt details'));
    for(const [label,value] of [['Report',report.report_id],['Room version',report.version_id],['Request',report.request_id],['Job',report.job_id]])if(value)details.append(node('p','',`${label}: ${value}`));
    for(const [kind,hashes] of [['Input',report.input_hashes],['Output',report.output_hashes],['Gate',report.gate_hashes]])for(const [path,hash] of Object.entries(hashes||{}))details.append(node('p','room-report-hash',`${kind} · ${path}\nSHA-256 ${hash}`));
    for(const limitation of limitations.slice(1))details.append(node('p','room-report-limit',limitation));card.append(details);return card;
  }
  async function qualification(){
    const status=window.refreshDungeonRoomReports?await window.refreshDungeonRoomReports():await api('/api/room-reports/status');
    const map=editor().getMap();if(status?.board_id!==map?.dungeon_id||status?.board_revision_id!==map?.revision_id)throw Error('The map changed while checking smoke-test reports. Refresh the current room.');
    return status;
  }
  function renderReportStatus(s,status){
    s.reportStatus.replaceChildren();const row=status?.rooms?.find(item=>item.room_id===s.root);
    s.reportStatus.append(node('p','room-report-state',reportState(row)));
    if(row?.report)s.reportStatus.append(button('View smoke-test report',()=>window.openDungeonRoomReport(s.root)));
  }
  async function refreshReportStatus(s){
    try{const status=await qualification();if(editor().getMap()?.dungeon_id===s.boardId)renderReportStatus(s,status);return status;}
    catch(failure){s.reportStatus.replaceChildren(node('p','level-note','Smoke-test status unavailable · '+failure.message));return null;}
  }
  function action(s,label,callback,editable=true){
    const item=button(label,async()=>{if(s.busy||(editable&&active(s)))return;lock(s,true);error(s,'');try{await callback();}catch(failure){error(s,failure.message);}finally{lock(s,false);}});
    if(editable)item.dataset.testEdit='1';return item;
  }
  function facts(s,inspection){
    s.inspection=inspection;s.scope.replaceChildren();s.contracts.replaceChildren();s.proposals.replaceChildren();s.blockers.replaceChildren();
    const board=editor().getMap(),required=new Set();
    for(const room of inspection.rooms||[])for(const local of room.readiness?.inputs||[]){
      const port=(board.levels||[]).flatMap(level=>level.entry_ports||[]).find(entry=>entry.path===local&&entry.required_by?.includes(room.id));
      if(port?.binding?.kind==='room')continue;
      const path=port?.binding?.kind==='starter'?port.binding.path:local;
      if(path.startsWith('in/')&&path!=='in/task.txt')required.add(path);
    }
    s.requiredInputPaths=[...required];s.inputNames.textContent=required.size?'Required named inputs: '+[...required].join(', '):'Your prompt supplies in/task.txt. Attach other inputs if needed.';attachmentSummary(s);
    s.scope.append(node('h3','','Test scope'));
    for(const id of inspection.included_room_ids||[]){
      const selected=s.selected.has(id),line=node('p','level-note',`${roomLabel(id)} · ${selected?'selected':'automatic prerequisite'}`);
      if(selected&&id!==s.root)line.append(' ',action(s,'Remove from selection',async()=>{s.selected.delete(id);resetRequest(s);await inspect(s);}));
      s.scope.append(line);
    }
    s.scope.append(node('p','level-note','Prerequisites are included automatically. The original room stays selected.'));
    s.blockers.append(node('h3','','Inspection findings'),node('p','level-note','These are diagnostic findings. Request preparation and the unchanged execution gates decide whether this test can run.'));
    for(const blocker of inspection.blockers||[])s.blockers.append(node('p','level-missing',blocker));
    s.contracts.append(node('h3','','Declared outputs and unchanged gates'));
    for(const room of inspection.rooms||[]){
      const card=node('article','doctor-fact');card.append(node('strong','',room.label||room.id));
      if(room.readiness?.inputs?.length)card.append(node('p','level-note',`Declared input slots: ${room.readiness.inputs.join(', ')}`));
      for(const output of room.outputs||[]){
        card.append(node('h4','',output.name||output.path),node('p','level-note',output.path));
        const basis=output.format_basis==='filename'?' (from filename; confirm)':'';
        card.append(node('p','level-note',`Format: ${output.format||'Unspecified'}${basis} · Interaction: ${output.interaction||'unspecified'}`));
        if(output.description)card.append(node('p','level-note',output.description));
        if(output.criteria)card.append(node('p','level-note',`Required outcome: ${output.criteria}`));
        if(output.acceptance)card.append(node('p','level-note',`Configured acceptance: ${output.acceptance}`));
        else card.append(node('p','level-missing','Independent acceptance check missing.'));
        if(output.constraints)card.append(node('p','level-note',`Constraints: ${output.constraints}`));
        if(output.required_libraries?.length)card.append(node('p','level-note',`Required libraries: ${output.required_libraries.join(', ')}`));
      }
      if(!room.outputs?.length)card.append(node('p','level-missing','No declared outputs.'));
      s.contracts.append(card);
    }
    if(inspection.facts?.length){const details=node('details');details.append(node('summary','','Configuration facts'));for(const fact of inspection.facts)if(fact.observed)details.append(node('p','level-note',fact.observed));s.contracts.append(details);}
    if(inspection.gate_plan?.length){
      const plans=node('details');plans.append(node('summary','','Proposed task-behavior test cases · unapplied'));
      for(const plan of inspection.gate_plan){
        plans.append(node('h4','',roomLabel(plan.room_id)),node('p','level-note',`Current gate coverage: ${plan.gate_strength.replaceAll('_',' ').toLowerCase()} · independent oracle unresolved`));
        for(const testCase of plan.cases||[])plans.append(node('p','level-note',`${testCase.kind.replaceAll('_',' ')}: ${testCase.proposal}`));
        if(plan.note)plans.append(node('p','level-note',plan.note));
      }
      s.contracts.append(plans);
    }
    s.proposals.append(node('h3','','Optional neighborhood suggestions'),node('p','level-note','These are contract-based proposals, not execution proof. Including rooms changes this test selection only; it does not connect or merge the original map.'));
    let count=0;
    for(const [kind,rows] of Object.entries(inspection.proposals||{}))for(const proposal of rows){
      const ids=(proposal.room_ids||[proposal.room_id]).filter(id=>id&&!s.selected.has(id));if(!ids.length)continue;count++;
      const card=node('article','doctor-fact'),label={before:'Before',after:'After',merge:'Test together'}[kind]||'Candidate';
      card.append(node('strong','',`${label}: ${ids.map(roomLabel).join(', ')}`));
      for(const reason of proposal.reasons||[])card.append(node('p','level-note',reason));
      card.append(action(s,'Include in test selection',async()=>{ids.forEach(id=>s.selected.add(id));resetRequest(s);await inspect(s);}));s.proposals.append(card);
    }
    if(!count)s.proposals.append(node('p','level-note','No additional contract-based candidates found.'));
    lock(s);
  }
  async function inspect(s){
    if(editor().getMap()?.dungeon_id!==s.boardId)throw Error('The active map changed. Reopen Room Tester from a room on the current map.');
    const payload={room_ids:[...s.selected]};if(s.request?.request_id)payload.request_id=s.request.request_id;
    const result=await api('/api/room-tester/inspect',payload);facts(s,result);return result;
  }
  function attachmentList(s){
    s.attachments.replaceChildren();const replacements=new Set([...s.files.files].map(file=>file.name));
    for(const file of s.retained)if(!replacements.has(file.name))s.attachments.append(node('p','level-note',`${file.name} · saved${file.input_path?' → '+file.input_path:''}`));
    for(const file of s.files.files)s.attachments.append(node('p','level-note',`${file.name} · ${Math.ceil(file.size/1024)} KB`));
    if(s.retained.length||s.files.files.length)s.attachments.append(action(s,'Clear attachments',async()=>{s.files.value='';s.retained=[];s.reuse=null;resetRequest(s);attachmentList(s);}));
    attachmentSummary(s);
    lock(s);
  }
  function attachmentSummary(s){
    const count=new Set([...s.retained.map(file=>file.name),...[...s.files.files].map(file=>file.name)]).size;
    s.attachmentSummary.textContent='Named input files'+(s.requiredInputPaths?.length?'':' (optional)')+(count?` · ${count} attached`:'');
  }
  const readFile=file=>new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve({name:file.name,base64:String(reader.result).split(',')[1]});reader.onerror=()=>reject(Error('Could not read '+file.name));reader.readAsDataURL(file);});
  async function reuseInputs(s,options){
    const saved=await api('/api/requests/'+encodeURIComponent(options.reuse_request_id)),map=editor().getMap();
    if(saved.request_id!==options.reuse_request_id||!saved.board_revision_id||saved.board_id!==map?.dungeon_id||saved.board_revision_id!==map?.revision_id||map.dungeon_id!==s.boardId)throw Error('These saved inputs belong to a different request, board or revision. Prepare the current request again before reusing them.');
    resetRequest(s);s.prompt.value=typeof options.prompt==='string'?options.prompt:saved.prompt||'';
    s.reuse=saved.request_id;s.retained=saved.attachments||[];s.files.value='';attachmentList(s);
  }
  async function start(s){
    if(!s.prompt.value.trim()){s.prompt.focus();throw Error('Supply the real test request.');}
    const sizes=new Map(s.retained.map(file=>[file.name,file.bytes]));for(const file of s.files.files)sizes.set(file.name,file.size);
    if(sizes.size>12||[...sizes.values()].some(size=>size>1048576)||[...sizes.values()].reduce((total,size)=>total+size,0)>2*1048576)throw Error('Attach at most 12 files, up to 1 MiB each and 2 MiB total.');
    await editor().persist();resetRequest(s);await inspect(s);
    const attachments=await Promise.all([...s.files.files].map(readFile));
    s.status.textContent='Preparing the selected test with real inputs…';s.results.replaceChildren();s.trace.replaceChildren();
    s.request=await api('/api/requests/prepare',{prompt:s.prompt.value,attachments,mode:'test',test_room_ids:[...s.selected],reuse_request_id:s.retained.length?s.reuse:null});
    s.reuse=s.request.request_id;s.retained=s.request.attachments||[];s.files.value='';attachmentList(s);
    const inspection=await inspect(s);
    if(s.request.state==='NEEDS_CONFIGURATION'||s.request.blockers?.length){
      s.status.textContent='Held · resolve the input or configuration blockers before running.';
      for(const blocker of s.request.blockers||[])if(!(inspection.blockers||[]).includes(blocker))s.blockers.append(node('p','level-missing',blocker));return;
    }
    s.request=await api('/api/requests/run',{request_id:s.request.request_id});
    if(!s.request.job_id){s.status.textContent='Held · test was not admitted.';for(const blocker of s.request.blockers||[])s.blockers.append(node('p','level-missing',blocker));return;}
    await poll(s);
  }
  function runStates(s){
    const states={};for(const event of s.job.events||[]){
      const id=s.request.board_room_map?.[event.room_id]||event.room_id;if(!id)continue;
      const value={room_attempt_started:'running',model_completed:'checking',station_completed:'checking',escalation_retry:'retry',blocked:'failed'}[event.event];
      if(value)states[id]=value;
      if(event.event==='gate_completed')states[id]=event.exit_code===0?'checking':'failed';
      if(event.event==='room_attempt_completed')states[id]=event.cleared?'passed':'failed';
    }
    document.dispatchEvent(new CustomEvent('dungeon-run-updated',{detail:{request:s.request,job:s.job,states}}));
  }
  async function outputs(s){
    const result=await api('/api/requests/'+encodeURIComponent(s.request.request_id)+'/results');s.results.replaceChildren();
    if(!result.ready){s.results.append(node('p','level-note','Verified files are not available yet.'));return;}
    s.results.append(node('h3','','Verified run files'),node('p','level-note','These files passed the configured gates for this input. Review the actual result against the intended task.'));
    const reports=result.room_reports||[],status=reports.length?await refreshReportStatus(s):null;
    if(reports.length){
      const section=node('section','room-smoke-reports');section.append(node('h3','','Smoke-test reports recorded'));
      for(const report of reports)section.append(reportCard(report,status?.rooms?.find(row=>row.room_id===report.room_id)));s.results.prepend(section);
    }else s.results.prepend(node('p','room-report-limit','No smoke-test report receipt was returned. Verified files alone do not establish current room qualification.'));
    for(const file of [...result.files].sort((a,b)=>Number(b.role==='terminal')-Number(a.role==='terminal'))){
      const row=node('article','request-output'),bytes=Uint8Array.from(atob(file.base64),char=>char.charCodeAt(0));
      row.append(node('p','',`${file.path} · ${file.bytes} bytes`));
      row.append(button('Save file',()=>{const url=URL.createObjectURL(new Blob([bytes])),link=node('a');link.href=url;link.download=file.path.split('/').pop();link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}));
      const preview=node('details','request-preview');preview.append(node('summary','','Preview actual output'));
      try{const text=new TextDecoder('utf-8',{fatal:true}).decode(bytes);preview.append(node('pre','',text.slice(0,20000)));if(text.length>20000)preview.append(node('p','level-note','Preview shortened. Save the file for its complete contents.'));}
      catch(failure){preview.append(node('p','level-note','Binary output · save to open it.'));}
      if(file.sha256)preview.append(node('p','level-note',`SHA-256: ${file.sha256}`));row.append(preview);s.results.append(row);
    }
  }
  async function poll(s){
    clearTimeout(s.timer);if(s.polling||!s.request?.job_id)return;s.polling=true;
    try{
      s.job=await api('/api/jobs/'+encodeURIComponent(s.request.job_id));runStates(s);
      s.status.textContent=s.job.status==='CLEARED'?'Configured test gates passed · review the actual outputs.':`Actual runner state: ${s.job.status.replaceAll('_',' ')}`;
      s.trace.replaceChildren();const receipts=node('details');receipts.append(node('summary','','Actual execution receipts'),node('pre','',JSON.stringify(s.job.events||[],null,2)));s.trace.append(receipts);
      if(['QUEUED','RUNNING'].includes(s.job.status))s.trace.append(action(s,'Pause at checkpoint',async()=>{await api('/api/pause',{job_id:s.request.job_id});await poll(s);},false));
      if(s.job.status==='PAUSED')s.trace.append(action(s,'Resume test',async()=>{await api('/api/resume',{job_id:s.request.job_id});await poll(s);},false));
      if(s.job.status==='CLEARED')await outputs(s);
      else s.results.replaceChildren(node('p','level-note','No verified outputs are released while this test is incomplete or held.'));
      if(['ANDON','FAILED','CANCELLED'].includes(s.job.status))s.results.prepend(node('p','room-report-limit','No passing smoke-test report was recorded for this run. The actual gate and worker outcomes remain in the execution receipts.'));
      if(['QUEUED','RUNNING','PAUSE_REQUESTED'].includes(s.job.status))s.timer=setTimeout(()=>poll(s),1500);
    }catch(failure){error(s,'Receipt refresh interrupted: '+failure.message);s.timer=setTimeout(()=>poll(s),3000);}
    finally{s.polling=false;lock(s);}
  }
  function createSession(root){
    const s={root,boardId:editor().getMap().dungeon_id,selected:new Set([root]),request:null,job:null,retained:[],reuse:null,busy:false,polling:false};
    s.body=node('div','doctor-workbench dungeon-level-panel room-tester-workbench');
    s.body.append(node('p','room-test-intro','Give this room a real input, run its existing checks, and inspect the result.'));
    s.status=node('p','doctor-status','Inspecting the selected room…');s.status.setAttribute('role','status');
    s.error=node('p','level-error');s.error.setAttribute('role','alert');s.error.hidden=true;
    s.scope=node('div');s.contracts=node('div');s.proposals=node('div');s.blockers=node('div');s.blockers.setAttribute('aria-label','Inspection findings');s.reportStatus=node('section','room-test-report-status');s.reportStatus.setAttribute('aria-label','Current room smoke-test status');
    const promptLabel=node('label','','Real test request · in/task.txt');s.prompt=node('textarea');s.prompt.rows=4;s.prompt.maxLength=4096;s.prompt.dataset.testEdit='1';s.prompt.setAttribute('aria-label','Real room test request');s.prompt.oninput=()=>resetRequest(s);promptLabel.append(s.prompt);
    s.files=node('input');s.files.type='file';s.files.multiple=true;s.files.dataset.testEdit='1';s.files.setAttribute('aria-label','Attach real named input files');s.files.onchange=()=>{resetRequest(s);attachmentList(s);};
    s.attachments=node('div','request-files');const fileLabel=node('label','','Named input attachments');fileLabel.append(s.files);
    s.inputNames=node('p','room-test-input-names','Checking required named inputs…');
    const attachmentDetails=node('details','room-test-attachments');s.attachmentSummary=node('summary','','Named input files (optional)');attachmentDetails.append(s.attachmentSummary,fileLabel,s.attachments);
    const controls=node('div','doctor-actions room-test-primary');const run=action(s,'Run real room test',()=>start(s));run.classList.add('room-test-run');controls.append(run);
    s.trace=node('div');s.results=node('div');
    const advanced=node('details','room-test-advanced');advanced.append(node('summary','','Test setup and gates'),s.scope,s.blockers,s.contracts,s.proposals,
      action(s,'Inspect current selection',async()=>{await editor().persist();resetRequest(s);await inspect(s);s.status.textContent='Inspection updated · test remains unverified.';}),
      action(s,'Refresh receipts',async()=>{if(s.request?.job_id)await poll(s);else await inspect(s);},false));
    s.body.append(s.error,promptLabel,s.inputNames,attachmentDetails,controls,s.status,s.reportStatus,s.results,s.trace,advanced);return s;
  }
  window.openDungeonRoomTester=async function(roomId,options={}){
    const map=editor().getMap(),root=roomId||editor().selected()?.id;
    if(!map?.rooms.some(room=>room.id===root)){editor().status('Select an existing room to test.');return;}
    const needsSetup=(map.run_readiness?.issues||[]).some(issue=>issue.room_id===root);
    if(needsSetup&&!options.skip_setup&&window.openDungeonRoomWorkshop)return window.openDungeonRoomWorkshop(root);
    const key=map.dungeon_id+'|'+root;let session=sessions.get(key);
    if(!session){session=createSession(root);sessions.set(key,session);}
    window.dungeonHUD.showPopup('Room Tester',session.body);
    lock(session,true);try{
      if(!active(session)){
        await editor().persist();
        if(options.reuse_request_id)await reuseInputs(session,options);
        else if(typeof options.prompt==='string'){session.prompt.value=options.prompt;session.prompt.dispatchEvent(new Event('input'));}
        if(session.request&&session.request.board_revision_id!==editor().getMap().revision_id)resetRequest(session);
        await inspect(session);
        if(options.reuse_request_id)session.status.textContent='Saved request inputs loaded. Review them, then choose Run real room test.';
      }else await poll(session);
    }catch(failure){error(session,failure.message);}finally{lock(session,false);}
    refreshReportStatus(session);
  };
  window.openDungeonRoomReport=async function(roomId){
    const body=node('div','room-test-report-view'),status=node('p','level-note','Reading the current smoke-test status…');body.append(status);window.dungeonHUD.showPopup('Room smoke-test report',body);
    try{
      const result=await qualification(),row=result.rooms?.find(item=>item.room_id===roomId);body.replaceChildren();
      if(row?.report)body.append(reportCard(row.report,row));else body.append(node('h3','',row?.label||roomLabel(roomId)),node('p','room-report-state',reportState(row)),node('p','level-note','No passing smoke-test report was returned for this version.'));
      if(row?.reason)body.append(node('p','level-note',row.reason));body.append(button('Test this room',()=>window.openDungeonRoomTester(roomId)));
    }catch(failure){status.textContent='Report status could not be read: '+failure.message;}
  };
  const openRoom=window.openDungeonRoom;
  window.openDungeonRoom=function(roomId){openedRoom=roomId;return openRoom.call(this,roomId);};
  const test=document.getElementById('rd-test');
  if(test)test.onclick=async()=>{
    const root=openedRoom||editor().selected()?.id;test.disabled=true;
    try{await window.saveDungeonRoom();await window.openDungeonRoomTester(root);}
    catch(failure){const body=node('div','doctor-workbench dungeon-level-panel');body.append(node('p','level-error',failure.message));window.dungeonHUD.showPopup('Room Tester',body);}
    finally{test.disabled=false;}
  };
  const legacy=document.getElementById('b-test-room');
  if(legacy)legacy.onclick=()=>window.openDungeonRoomTester(editor().selected()?.id);
  const recordFix=document.getElementById('rd-record-fix');
  if(recordFix&&test)recordFix.onclick=test.onclick;
})();
