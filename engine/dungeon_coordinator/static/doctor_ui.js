'use strict';
(function(){
  const roomCount=n=>n===1?'1 room':`${n} rooms`;
  const editor=()=>window.dungeonBoardEditor,$=id=>document.getElementById(id);
  const el=(tag,text)=>{const n=document.createElement(tag);if(text)n.textContent=text;return n;};
  let session=null,tab='Findings',timer=null,focus=0,activeBody=null;
  async function api(path,data){const r=await fetch(path,data?{method:'POST',headers:{'Content-Type':'application/json','X-Dungeon-Request':'1'},body:JSON.stringify(data)}:{});const value=await r.json();if(!r.ok)throw Error(value.error||'Doctor operation failed');return value;}
  const button=(text,fn)=>{const b=el('button',text);b.type='button';b.onclick=async()=>{b.disabled=true;try{await fn();}catch(e){const status=activeBody?.querySelector('.doctor-status');if(status)status.textContent=e.message;else editor().status(e.message);}finally{b.disabled=false;}};return b;};
  function field(parent,label,input){const caption=el('label',label);input.id='doctor-'+label.toLowerCase().replace(/\W+/g,'-');caption.htmlFor=input.id;parent.append(caption,input);return input;}
  async function begin(scope,ids){
    await editor().persist();let requestId=null;const saved=localStorage.getItem('dungeon-active-request');
    if(saved){const request=await api('/api/requests/'+saved).catch(()=>null),map=editor().getMap();if(request?.board_id===map.dungeon_id&&request.board_revision_id===map.revision_id)requestId=saved;}
    session=await api('/api/doctors/start',{scope,room_ids:ids,request_id:requestId});localStorage.setItem('dungeon-doctor-session',session.session_id);tab='Findings';focus=0;render();
  }
  window.openDungeonDoctor=async({scope='room',roomIds}={})=>{
    clearTimeout(timer);
    if(scope==='room'&&!roomIds&&editor().selected())roomIds=[editor().selected().id];
    if(scope==='dungeon'||roomIds?.length){try{await begin(scope,roomIds||[]);}catch(e){editor().status(e.message);}return;}
    const body=el('div');activeBody=body;body.className='doctor-workbench';body.append(el('p',scope==='level'?'Select the rooms to inspect together. This is a room group until a level and its exit contract are declared.':'Select a room to inspect.'));
    const list=el('div');list.className='doctor-room-selection';const inputs=[];
    for(const room of [...editor().getMap().rooms].sort((a,b)=>window.dungeonLibrarySearch.compare(a.label,b.label))){const label=el('label'),input=el('input');input.type=scope==='room'?'radio':'checkbox';input.name='doctor-room-choice';input.value=room.id;label.append(input,document.createTextNode(room.label));list.append(label);inputs.push(input);}
    const status=el('p');status.className='doctor-status';body.append(list,status,button('Inspect selected rooms',()=>begin(scope,inputs.filter(i=>i.checked).map(i=>i.value))));window.dungeonHUD.showPopup(scope==='level'?'Level Doctor':'Room Doctor',body);
  };
  function interview(panel){
    const q=session.next_question;
    if(!q){panel.append(el('p','The planned interview questions are settled. Findings and repairs still require verification.'));return;}
    panel.append(el('h3',q.text),el('p',q.recommendation));const answer=field(panel,'Your decision',el('textarea'));answer.maxLength=500;answer.rows=4;
    panel.append(button('Record answer & continue',async()=>{session=await api('/api/doctors/answer',{session_id:session.session_id,revision:session.revision,question_id:q.id,answer:answer.value});render();}));
    if(session.answers.length){const history=el('details');history.append(el('summary','Earlier decisions'));for(const a of session.answers)history.append(el('p',`${a.question_id}: ${a.answer} · owner statement, unverified`));panel.append(history);}
  }
  function findings(panel){
    panel.append(button('Specify missing output contracts…',()=>window.reviewDungeonHandoffs(session.scope==='room'?session.snapshot.rooms[0].id:undefined)));
    for(const fact of [...session.snapshot.facts].sort((a,b)=>Number(b.issue)-Number(a.issue))){const row=el('article');row.className='doctor-fact';row.append(el('strong',fact.issue?fact.code.replaceAll('_',' '):'Executor'),el('p',fact.observed));const source=el('details');source.append(el('summary','Evidence source'),el('small',fact.id+' · '+fact.source));row.append(source);panel.append(row);}
  }
  function reports(panel){
    const facts=[...session.snapshot.facts].sort((a,b)=>Number(b.issue)-Number(a.issue));
    const select=field(panel,'Start with this evidence',el('select'));for(const [i,f] of facts.entries()){const o=el('option',`${f.id} · ${f.observed}`);o.value=i;select.append(o);}for(const [i,a] of session.answers.entries()){const o=el('option',`A${String(i+1).padStart(4,'0')} · Owner: ${a.answer}`);o.value=facts.length+i;select.append(o);}select.value=String(focus);select.onchange=()=>{focus=Number(select.value);};
    panel.append(el('p','Each report covers at most three facts from this selection. Both producers receive identical inputs and gates. Evidence consistency is checked; a diagnosis remains unverified.'));
    const launch=producer=>async()=>{session=await api('/api/doctors/run',{session_id:session.session_id,revision:session.revision,producer,focus});tab='Reports';render();};
    const actions=el('div');actions.className='doctor-actions';actions.append(button('Generate script report',launch('script')),button('Ask local model',launch('model')));panel.append(actions);
    for(const run of [...session.runs].reverse()){
      const row=el('article');row.className='doctor-report';row.append(el('h3',`${run.producer==='script'?'Script':'Local model'} · ${run.evidence_status==='REJECTED_BY_EVIDENCE_GATE'?'Report held':run.evidence_status==='EVIDENCE_CONSISTENT_UNVERIFIED_DIAGNOSIS'?'Evidence checked':run.job_status==='ANDON'||run.job_status==='FAILED'?'Report held':run.job_status}`),el('p',`${run.evidence_status.replaceAll('_',' ')} · interview revision ${run.revision}`),el('p',`Covers ${run.context.coverage.selected.join(', ')} of ${run.context.coverage.total_facts} available facts.`));
      if(run.rejection)row.append(el('p',run.rejection));
      if(run.report){for(const hypothesis of run.report.hypotheses)row.append(el('p','Hypothesis: '+hypothesis.statement));for(const plan of run.report.repair_plan)row.append(el('p',plan.action+' ['+plan.evidence_ids.join(', ')+']'));const checks=el('details');checks.append(el('summary','Verification plan'));for(const step of run.report.verification_plan)checks.append(el('p',step));row.append(checks);}
      const receipt=el('details');receipt.append(el('summary','Run receipt'),el('pre',JSON.stringify({job_id:run.job_id,input_sha256:run.context_sha256,evidence_gate_sha256:run.evidence_gate_sha256,report_sha256:run.report_sha256,contract:run.contract},null,2)));row.append(receipt);panel.append(row);
    }
  }
  function repair(panel){
    panel.append(el('p','Create an untested fork with revised work instructions. The original board, artifact handoffs and acceptance checks are retained. Script changes and missing tool adapters cannot be repaired through a prompt.'));
    const select=field(panel,'Room to repair',el('select'));for(const room of session.snapshot.rooms){const option=el('option',room.label);option.value=room.id;select.append(option);}
    const mission=field(panel,'Revised work instructions',el('textarea'));mission.maxLength=1400;mission.rows=6;
    panel.append(button('Create repair fork',async()=>{const board=await api('/api/doctors/repair',{session_id:session.session_id,revision:session.revision,room_id:select.value,instructions:mission.value});await editor().replace(board,select.value);window.dungeonHUD.closeAll();await window.openDungeonRoom(select.value);editor().status('Untested repair fork opened. Run the original task and unchanged gates to verify it.');}));
  }
  async function refresh(){
    session=await api('/api/doctors/'+session.session_id);render();
  }
  function render(){
    clearTimeout(timer);const body=el('div');body.className='doctor-workbench';activeBody=body;
    body.append(el('p',`${roomCount(session.snapshot.rooms.length)} inspected · ${session.snapshot.facts.filter(f=>f.issue).length} configuration findings. Findings do not establish a module-quality failure.`));
    if(session.scope==='level')body.append(el('p',session.snapshot.scope_note));
    if(session.source_changed){body.append(el('p','Source changed: this inspection is historical. Inspect the source again before answering, reporting or repairing.'));body.append(button('Inspect current board again',()=>window.openDungeonDoctor({scope:session.scope,roomIds:session.scope==='dungeon'?undefined:session.snapshot.rooms.map(r=>r.id)})));}
    const tabs=el('div');tabs.className='hud-tabs';for(const name of ['Findings','Interview','Reports','Repair']){const b=button(name,()=>{tab=name;render();});b.setAttribute('aria-selected',String(name===tab));tabs.append(b);}body.append(tabs);
    const panel=el('div');panel.className='doctor-panel';({Findings:findings,Interview:interview,Reports:reports,Repair:repair})[tab](panel);
    if(session.source_changed)for(const b of panel.querySelectorAll('button'))b.disabled=true;
    const status=el('p');status.className='doctor-status';status.setAttribute('role','status');body.append(panel,status);
    if(session.next_question&&tab==='Findings')body.append(button('Answer the next question',()=>{tab='Interview';render();}));
    body.append(button('Refresh inspection receipts',refresh));window.dungeonHUD.showPopup(`${session.scope[0].toUpperCase()+session.scope.slice(1)} Doctor`,body);
    if(session.runs.some(r=>['QUEUED','RUNNING'].includes(r.job_status)))timer=setTimeout(()=>{if(!body.isConnected||document.querySelector('.hud-overlay').hidden)return;refresh().catch(e=>{status.textContent=e.message;});},1800);
  }
  const footer=document.querySelector('.hud-room-footer');footer.insertBefore(button('Diagnose',()=>window.openDungeonDoctor({scope:'room'})),$('rd-save'));
  const resume=button('Resume doctor interview',async()=>{const id=localStorage.getItem('dungeon-doctor-session');if(!id)throw Error('No doctor interview is saved in this browser');session=await api('/api/doctors/'+id);tab='Findings';render();});resume.id='resume-doctor-interview';document.querySelector('.hud-storage').append(resume);
})();
