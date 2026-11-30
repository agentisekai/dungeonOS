'use strict';
(function(){
  const pointer='dungeon-module-build-session';
  let session=null,sources=[],categories=[],root=null,busy=false,epoch=0,editing=null,editingPurpose=null,purposeDraft=null,target=null,draftFields=[];
  const setup={objective:'',context:'',method:'',dependency:''};
  const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=String(text);if(cls)n.className=cls;return n;};
  async function api(path,data){
    const response=await fetch(path,data===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-Dungeon-Request':'1'},body:JSON.stringify(data)});
    const value=await response.json();if(!response.ok)throw Error(value.error||'The planner could not save this step.');return value;
  }
  const payload=(record,extra={})=>({session_id:record.session_id,revision:record.revision,...extra});
  const remember=()=>{if(session)localStorage.setItem(pointer,session.session_id);};
  function button(text,work,primary=false){
    const n=el('button',text,primary?'workshop-primary':'');n.type='button';n.onclick=()=>perform(work);return n;
  }
  async function perform(work){
    if(busy)return;const token=epoch,shown=root;busy=true;
    for(const n of shown.querySelectorAll('button,input,textarea,select'))n.disabled=true;
    try{
      const update=await work(()=>epoch===token&&shown.isConnected);
      if(epoch!==token)return;
      if(update?.session){if(update.session.mode!=='module_build')throw Error('Select a saved module-planning interview.');session=update.session;editing=session.draft?.revision===session.revision?session.draft.editing_id:null;remember();}
      if(update?.board){
        if(!shown.isConnected||!update.boardCurrent?.())return;
        await window.dungeonBoardEditor.replace(update.board);
        if(epoch!==token||!shown.isConnected||window.dungeonBoardEditor.getMap()!==update.board)return;
      }
      if(update?.sources)sources=update.sources;
      for(const source of update?.imported||[]){if(source.name==='grill-me')setup.method=source.module_id;if(source.name==='grilling')setup.dependency=source.module_id;}
      if(update?.importedTarget){if(shown.isConnected)await window.openDungeonModuleBuilder({module_id:update.importedTarget});return;}
      if(update?.workshop){if(shown.isConnected)window.openDungeonRoomWorkshopRecord(update.workshop);return;}
      if(update?.workflowTest){if(shown.isConnected)window.openDungeonRoomTester(update.workflowTest,{prompt:session.objective});return;}
      if(update?.close){window.dungeonHUD.closeAll();return;}
      if(update?.render===false)return;
      if(shown.isConnected)render();
    }catch(error){
      if(epoch!==token||!shown.isConnected)return;
      const line=shown.querySelector('[role="alert"]');line.hidden=false;line.textContent=error.message;
      if(session){try{
        const pending=Object.fromEntries(draftFields.map(field=>[field.id,field.control.value]));
        const refreshed=await api('/api/doctors/'+encodeURIComponent(session.session_id));
        if(epoch!==token||!shown.isConnected)return;
        if(refreshed.mode!=='module_build')throw Error('Select a saved module plan.');
        if(editing&&!refreshed.resolutions[editing])editing=null;
        const allowed=new Set(refreshed.frontier.map(node=>node.id));if(editing&&refreshed.resolutions[editing])allowed.add(editing);
        const retained=Object.fromEntries(Object.entries(pending).filter(([id])=>allowed.has(id)));
        if(Object.keys(retained).length)refreshed.draft={revision:refreshed.revision,answers:retained,editing_id:editing&&allowed.has(editing)?editing:null};
        session=refreshed;remember();render();const current=root.querySelector('[role="alert"]');current.hidden=false;current.textContent=error.message+' Saved state refreshed; review the remaining answers before submitting.';
      }catch(refreshError){if(epoch===token&&shown.isConnected)line.textContent+=' Reopen the saved plan to refresh its state.';}}
    }finally{if(epoch===token){busy=false;for(const n of root?.querySelectorAll('button,input,textarea,select')||[])n.disabled=n.hasAttribute('data-planner-lock');}}
  }
  function field(parent,label,type='textarea',value=''){
    const wrap=el('label',label,'workshop-field'),input=el(type==='select'?'select':type==='file'?'input':'textarea');
    if(type==='file')input.type='file';else if(type!=='select')input.rows=3;
    input.setAttribute('aria-label',label);if(type!=='select'&&type!=='file')input.value=value;
    wrap.append(input);parent.append(wrap);return input;
  }
  function option(select,value,label){const item=el('option',label);item.value=value;select.append(item);}
  function sourcePicker(main,name,label,key){
    const select=field(main,label,'select');option(select,'','Choose a source version…');
    const versions=new Map();for(const item of sources.filter(source=>source.name===name)){if(!versions.has(item.source_sha256)||item.module_id===setup[key])versions.set(item.source_sha256,item);}
    const choices=Array.from(versions.values());
    for(const source of choices)option(select,source.module_id,`${source.display_name||source.name} · ${source.source_sha256.slice(0,12)}`);
    if(!setup[key]&&choices.length===1)setup[key]=choices[0].module_id;
    select.value=setup[key];select.onchange=()=>{setup[key]=select.value;};return choices.length;
  }
  async function sourceList(){const summary=await api('/api/module-library');categories=summary.purpose_categories||categories;return summary.items;}
  function startPanel(main,footer){
    main.append(el('h3','What should this module accomplish?','workshop-question'),el('p',target?'The selected source is retained as design context. The current map is the target for room refinement.':'Plan the current map before refining its rooms.','workshop-hint'));
    const objective=field(main,'Desired result','textarea',setup.objective);objective.maxLength=1400;objective.oninput=()=>{setup.objective=objective.value;};
    const context=field(main,'Context you already have (optional)','textarea',setup.context);context.maxLength=8192;context.oninput=()=>{setup.context=context.value;};
    const details=el('details',undefined,'workshop-extra');details.open=!sources.some(s=>s.name==='grill-me')||!sources.some(s=>s.name==='grilling');details.append(el('summary','Interview method sources'));
    const a=sourcePicker(details,'grill-me','grill-me source version','method'),b=sourcePicker(details,'grilling','grilling dependency version','dependency');
    details.append(el('p','These are inert source records. Source import grants no tools and does not install a skill.','workshop-hint'));
    const upload=field(details,'Import method SKILL.md files','file');upload.accept='.md,text/markdown,text/plain';upload.multiple=true;
    upload.onchange=()=>{const files=Array.from(upload.files||[]);perform(async()=>{
      if(!files.length||files.length>4)throw Error('Choose one to four markdown source files.');
      const imported=[];for(const file of files){if(file.size>32768)throw Error('Each source file must be at most 32 KiB.');imported.push(await api('/api/module-library/import-markdown',{markdown:new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(await file.arrayBuffer()),source_ref:'upload:'+file.name}));}
      return {sources:await sourceList(),imported};
    });};main.append(details);
    if(!a||!b)main.append(el('p','Import the named source and its grilling dependency, then choose their pinned versions. Nothing is downloaded automatically.','workshop-hint'));
    footer.append(button('Start planning',async()=>{
      if(!setup.method||!setup.dependency)throw Error('Choose both interview source versions.');
      return {session:await api('/api/module-builder/start',{module_id:setup.method,dependency_module_id:setup.dependency,objective:setup.objective,supplied_context:setup.context,target_module_id:target})};
    },true));
  }
  function reviewRows(main,record){
    const details=el('details',undefined,'workshop-extra');details.append(el('summary',`Saved decisions · ${Object.keys(record.resolutions).length}`));
    for(const node of record.nodes){const answer=record.resolutions[node.id];if(!answer)continue;
      const row=el('div',undefined,'workshop-output-review');row.append(el('h4',node.question),el('p',answer.answer));
      if(node.kind==='decision'){const revise=el('button','Revise answer');revise.type='button';revise.onclick=()=>{editing=node.id;render();};row.append(revise);}else row.append(el('p',answer.origin==='SUPPLIED_ARTIFACT_CONTAINS_PREDICATE'?'Supplied text presence checked; not a truth or correctness claim.':'Pinned source text checked; no broader fact claim.','workshop-hint'));
      details.append(row);
    }main.append(details);
  }
  function editPanel(main,footer,record){
    const node=record.nodes.find(n=>n.id===editing);main.append(el('h3',node.question,'workshop-question'));
    const saved=record.draft?.revision===record.revision?record.draft.answers[node.id]:undefined;
    const answer=field(main,'Revised answer','textarea',saved??record.resolutions[node.id].answer);answer.maxLength=4000;draftFields=[{id:node.id,control:answer}];
    main.append(el('p','Saving a revision clears dependent answers and the previous confirmation. Other decisions remain saved.','workshop-hint'));
    const back=el('button','Back to plan');back.type='button';back.onclick=()=>{editing=null;render();};footer.append(back,button('Save revision',async()=>({session:await api('/api/module-builder/answer',payload(record,{decision_id:node.id,answer:answer.value}))}),true));
  }
  function captureDraft(){return {answers:Object.fromEntries(draftFields.map(f=>[f.id,f.control.value])),editing_id:editing};}
  async function retainDraft(record,draft){
    if(Object.keys(draft.answers).length)await api('/api/module-builder/draft',payload(record,draft));
  }
  async function evidenceMutation(record,path,extra,draft,alive){
    if(!alive())return {};
    await retainDraft(record,draft);if(!alive())return {};
    const updated=await api('/api/module-builder/'+path,payload(record,extra));if(!alive())return {};
    return {session:updated};
  }
  function evidencePanel(main,record){
    const items=Object.values(record.evidence_files||{}),details=el('details',undefined,'workshop-extra');
    details.dataset.plannerEvidence='';
    details.append(el('summary',`Drafts and source files · ${items.length}`),el('p','UTF-8 text only · up to 4 files per add, 32 KiB each; 8 active files / 64 KiB total. Files remain source data.','workshop-hint'));
    const picker=field(details,'Choose drafts and source files','file');picker.multiple=true;picker.accept='.txt,.md,.json,.csv,.diff,.py,.js,.html,.svg,.xml';
    const add=button('Add evidence',async alive=>{
      const draft=captureDraft(),selected=Array.from(picker.files||[]);
      if(!selected.length||selected.length>4)throw Error('Choose one to four UTF-8 evidence files.');
      const attachments=[];
      for(const file of selected){
        if(!/\.(txt|md|json|csv|diff|py|js|html|svg|xml)$/i.test(file.name)||file.name.startsWith('.')||/[\/\\\x00-\x1f]/.test(file.name))throw Error('Choose supported named text files; extract binary documents to UTF-8 text first.');
        if(!file.size||file.size>32768)throw Error('Each evidence file must contain 1 byte to 32 KiB of UTF-8 text.');
        const buffer=await file.arrayBuffer();if(!alive())return {};
        let text;try{text=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(buffer);}catch{throw Error('Evidence must be valid UTF-8 text. Extract binary documents first.');}
        if(text.includes('\x00'))throw Error('Binary evidence is unsupported. Supply UTF-8 text without NUL bytes.');
        attachments.push({name:file.name,base64:btoa(String.fromCharCode(...new Uint8Array(buffer)))});
      }
      if(!alive())return {};
      return evidenceMutation(record,'evidence',{attachments},draft,alive);
    });
    details.append(add);
    for(const item of items){
      const row=el('div',undefined,'workshop-output-review');row.append(el('strong',item.name),el('p',`${item.bytes} bytes · ${item.encoding} · SHA256 ${item.sha256.slice(0,12)}`,'workshop-hint'));row.title=`${item.artifact_id} · ${item.sha256}`;
      const remove=button('Remove',async alive=>{const draft=captureDraft();return evidenceMutation(record,'remove-evidence',{name:item.name},draft,alive);});
      if(record.source_changed){remove.disabled=true;remove.setAttribute('data-planner-lock','');}row.append(remove);details.append(row);
    }
    if(record.source_changed){for(const control of [picker,add]){control.disabled=true;control.setAttribute('data-planner-lock','');}}
    main.append(details);
  }
  function factControls(facts,fact,record){
    facts.append(el('p',fact.question));
    if(fact.source_requirement){facts.append(button('Check pinned source text',async alive=>{const draft=captureDraft();return evidenceMutation(record,'source-fact',{fact_id:fact.id,...fact.source_requirement},draft,alive);}));return;}
    if(fact.artifact_requirement?.kind==='text_contains'){
      const requirement=fact.artifact_requirement,item=Object.values(record.evidence_files||{}).find(value=>value.artifact_id===requirement.artifact_id);
      facts.append(el('p',item?`Declared text in ${item.name}`:'Declared supplied-text predicate', 'workshop-hint'),el('pre',requirement.quote,'workshop-existing'),el('p','Checks this exact text is present; it does not establish truth or task correctness.','workshop-hint'));
      const check=button('Check supplied text',async alive=>{const draft=captureDraft();return evidenceMutation(record,'evidence-fact',{fact_id:fact.id},draft,alive);});
      if(!item){check.disabled=true;check.setAttribute('data-planner-lock','');facts.append(el('p','This check names a previous file version. Export a fresh planning packet and review an updated evidence requirement.','workshop-hint'));}facts.append(check);
    }else{
      facts.append(el('p','Supply relevant drafts or source files, then refresh the planning packet for evidence-specific questions. Broader factual verification still needs a retrieval adapter. Independent decisions can continue.','workshop-hint'));
      const supply=el('button','Add supporting files');supply.type='button';supply.onclick=()=>{const panel=facts.closest('.module-builder')?.querySelector('[data-planner-evidence]');if(panel){panel.open=true;panel.querySelector('input[type="file"]')?.focus();}};facts.append(supply);
    }
  }
  function agentQuestions(main,footer,record){
    const pending=record.question_proposal,live=pending?.revision===record.revision;
    const details=el('details',undefined,'workshop-extra');details.open=Boolean(live);details.append(el('summary',live?'Review proposed questions':'Plan with your own agent'));
    const exchange=el('details',undefined,'workshop-extra');exchange.open=!live;exchange.append(el('summary','Planning packet and response file'),el('p','Export the selected sources, the skill reading, saved answers and current purposes for an agent you choose. The packet carries two response schemas: purposes first, then questions. Import each JSON response here. Nothing is sent to a model automatically.','workshop-hint'));
    exchange.append(button('Download planning packet',async alive=>{
      const draft=captureDraft();await retainDraft(record,draft);if(!alive())return {};
      const packet=await api('/api/module-builder/question-context',payload(record));if(!alive())return {};
      const url=URL.createObjectURL(new Blob([JSON.stringify(packet,null,2)+'\n'],{type:'application/json'})),a=el('a');a.href=url;a.download=`${record.session_id}-r${record.revision}-planning.json`;a.click();setTimeout(()=>URL.revokeObjectURL(url),0);return {session:await api('/api/doctors/'+record.session_id)};
    }));
    const file=field(exchange,'Agent question proposal JSON','file');file.accept='.json,application/json';
    exchange.append(button('Import question proposal',async alive=>{
      const selected=file.files?.[0];if(!selected||selected.size>98304)throw Error('Choose the agent JSON response, up to 96 KiB.');
      const draft=captureDraft(),bytes=await selected.arrayBuffer();if(!alive())return {};
      const proposal=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));
      await retainDraft(record,draft);if(!alive())return {};
      return {session:await api('/api/module-builder/question-proposal',payload(record,{proposal}))};
    }));
    const purposeFile=field(exchange,'Agent purpose proposal JSON','file');purposeFile.accept='.json,application/json';
    exchange.append(button('Import purpose proposal',async alive=>{
      const selected=purposeFile.files?.[0];if(!selected||selected.size>98304)throw Error('Choose the purpose JSON response, up to 96 KiB.');
      const draft=captureDraft(),bytes=await selected.arrayBuffer();if(!alive())return {};
      const proposal=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));
      await retainDraft(record,draft);if(!alive())return {};
      return {session:await api('/api/module-builder/purpose-proposal',payload(record,{proposal}))};
    }));
    if(live){
      details.append(el('h3','Proposed tree · not applied'),el('p','Review the questions and dependencies. These are unverified suggestions; they cannot answer for you or qualify a room.','workshop-hint'));
      for(const node of pending.nodes){if(record.resolutions[node.id])continue;
        const card=el('section',undefined,'workshop-output-review');card.append(el('h4',node.question),el('p',node.kind==='fact'?'Needs factual evidence':'Owner decision'),el('p',node.reason));
        if(node.recommendation)card.append(el('p','Suggestion: '+node.recommendation));
        card.append(el('p',node.requires.length?'After: '+node.requires.join(', '):'Ready independently','workshop-hint'));details.append(card);
      }
      if(pending.removed_ids.length)details.append(el('p','Replaces unresolved questions: '+pending.removed_ids.join(', '),'workshop-hint'));
      const draft=record.draft?.revision===record.revision?record.draft.answers:{};
      if(Object.values(draft).some(value=>value.trim()))details.append(el('p','Unfinished answers are saved. Keep the current questions to finish or clear those answers before replacing their questions.','workshop-hint'));
      footer.append(button('Keep current questions',async()=>({session:await api('/api/module-builder/dismiss-questions',payload(record,{proposal_id:pending.proposal_id}))})),button('Use proposed questions',async()=>{
        return {session:await api('/api/module-builder/accept-questions',payload(record,{proposal_id:pending.proposal_id}))};
      },true));
    }
    details.append(exchange);main.append(details);
  }
  function workflowScope(record,alive){
    const editor=window.dungeonBoardEditor,map=editor?.getMap(),content=JSON.stringify(map),id=map?.dungeon_id,revision=map?.revision_id;
    return ()=>Boolean(map)&&alive()&&session===record&&session.revision===record.revision&&editor?.getMap()===map&&map?.dungeon_id===id&&map?.revision_id===revision&&JSON.stringify(map)===content;
  }
  function workflowPayload(record,extra={}){return payload(record,{review_digest:record.review_digest,...extra});}
  function downloadWorkflow(packet,record){
    const url=URL.createObjectURL(new Blob([JSON.stringify(packet,null,2)+'\n'],{type:'application/json'})),link=el('a');
    link.href=url;link.download=`${record.session_id}-r${record.revision}-workflow-context.json`;link.click();setTimeout(()=>URL.revokeObjectURL(url),0);
  }
  function workflowRoom(parent,room){
    const details=el('details',undefined,'workshop-extra');details.append(el('summary',`${room.label} · ${room.station_id?'Script: '+room.station_id:'Model: '+(room.model||room.model_tier||'configured route')}`));
    details.append(el('p',room.purpose||room.purpose_category||'Purpose not specified'));
    const bound=(map,arrow)=>Object.entries(map||{}).map(([name,path])=>name+' '+arrow+' '+path).join('; ');
    if(Object.keys(room.needs||{}).length)details.append(el('p','Needs: '+bound(room.needs,'←'),'workshop-hint'));
    if(Object.keys(room.provides||{}).length)details.append(el('p','Provides: '+bound(room.provides,'→'),'workshop-hint'));
    details.append(el('pre',room.instructions||room.mission||'','workshop-existing'));
    details.append(el('p',`Room ${room.room_id} · ${room.implementation_state||'Configured, untested'}`,'workshop-hint'));
    details.append(el('p','Requires: '+((room.depends_on||[]).join(', ')||'No prior room'),'workshop-hint'));
    for(const [name,paths,contracts] of [['Inputs',room.inputs,room.input_contracts],['Outputs',room.outputs,room.output_contracts]]){
      details.append(el('h4',name));
      for(const path of paths||[]){const contract=contracts?.[path];details.append(el('p',path));if(contract)details.append(el('pre',JSON.stringify(contract,null,2),'workshop-existing'));}
    }
    details.append(el('h4','Independent output checks'));
    for(const check of room.checks||[]){details.append(el('pre',JSON.stringify(check,null,2),'workshop-existing'));if(['non_empty','json_required_keys'].includes(check.kind))details.append(el('p','Structural check; task behavior still requires review.','workshop-hint'));}
    if(!room.checks?.length)details.append(el('p','No output checks configured.','workshop-hint'));
    details.append(el('p','Untested · implementation selection does not enable a provider or grant tools.','workshop-hint'));parent.append(details);
  }
  function workflowPanel(main,record){
    if(!record.confirmed||!record.review?.target_module_id)return;
    const pending=record.workflow_proposal,live=pending?.revision===record.revision,applied=record.workflow_applied;
    const panel=el('details',undefined,'workshop-extra');panel.open=Boolean(live);panel.dataset.workflowReview='';
    panel.append(el('summary','Build a connected workflow'),el('p','Use your own agent to propose rooms, exact inputs, outputs, dependencies and independent checks. Review the complete workflow before creating a new untested candidate. Nothing runs here.','workshop-hint'));
    const exchange=el('details',undefined,'workshop-extra');exchange.open=!live;exchange.append(el('summary','Workflow packet and response file'));
    exchange.append(button('Download workflow packet',async alive=>{
      const current=workflowScope(record,alive),draft=captureDraft();await retainDraft(record,draft);if(!current())return {};
      const packet=await api('/api/module-builder/workflow-context',workflowPayload(record));if(!current())return {};
      if(new TextEncoder().encode(JSON.stringify(packet)).length>262144)throw Error('The workflow packet exceeds 256 KiB.');
      downloadWorkflow(packet,record);return {render:false};
    }));
    const picker=field(exchange,'Agent workflow proposal JSON','file');picker.accept='.json,application/json';
    exchange.append(button('Import workflow proposal',async alive=>{
      const current=workflowScope(record,alive),draft=captureDraft(),file=picker.files?.[0];
      if(!file||file.size>98304)throw Error('Choose a workflow JSON response up to 96 KiB. Download its confirmed workflow packet first.');
      const bytes=await file.arrayBuffer();if(!current())return {};
      const proposal=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));
      await retainDraft(record,draft);if(!current())return {};
      const updated=await api('/api/module-builder/workflow-proposal',workflowPayload(record,{proposal}));if(!current())return {};
      return {session:updated};
    }));panel.append(exchange);
    if(applied){panel.append(el('p',`Candidate ${applied.board_id} was created without running it. Request Desk shows current reports; supply real inputs and explicitly Test the whole workflow.`,'workshop-hint'));}
    if(live){
      panel.append(el('h3',pending.label),el('p',pending.description||''),el('p',applied?.proposal_id===pending.proposal_id?'Workflow candidate created':'Proposed workflow · untested, not applied','workshop-hint'));
      if(pending.summary){const summary=el('details',undefined,'workshop-extra');summary.append(el('summary','Workflow and source details'),el('pre',JSON.stringify(pending.summary,null,2),'workshop-existing'));panel.append(summary);}
      const credits=el('details',undefined,'workshop-extra');credits.append(el('summary','Source credits'),el('p',pending.module?.source_author||'Retained source attribution'),el('p',pending.module?.source||pending.module?.name||''));panel.append(credits);
      for(const room of pending.module?.rooms||[])workflowRoom(panel,room);
      const accounted=pending.module?.source_capabilities||[];
      if(accounted.length){
        const name=d=>d.reference||d.declaration_path.join('.'),count=items=>items.reduce((n,item)=>n+item.declarations.length,0);
        const groups=[[accounted.filter(item=>item.status==='omitted'),'Left out of this workflow','The candidate runs without these. To change one, revise the owner decision it cites or dismiss this proposal and plan more questions.'],
          [accounted.filter(item=>item.status==='covered'),'Covered by this workflow','The proposal author says so. Check that the named input or room really handles it.']];
        const open=el('details',undefined,'workshop-extra');open.open=true;
        open.append(el('summary',`Source capabilities accounted for · ${count(accounted)}`),el('p','The source declares these. Nothing is installed, staged or granted for any of them.','workshop-hint'));
        for(const [items,title,note] of groups){
          if(!items.length)continue;
          const group=el('div',undefined,'workshop-output-review');group.append(el('h4',`${title} · ${count(items)}`),el('p',note,'workshop-hint'));
          for(const item of items){const row=el('div');row.append(el('strong',item.declarations.map(name).join(', ')),el('p',(item.status==='covered'?`Covered by ${item.covered_by}. `:'')+item.reason),el('p','Grounded in: '+item.evidence_ids.join(', '),'workshop-hint'));group.append(row);}
          open.append(group);
        }
        panel.append(open);
      }
      const asked=pending.module?.intake_fields||[];
      if(asked.length)panel.append(el('p','Asked each run before any room runs: '+asked.map(f=>f.label||f.id).join('; ')+'. Asking queues nothing.','workshop-hint'));
      const trace=pending.module?.trace||[];
      if(trace.length){
        const count=to=>trace.filter(item=>item.to===to).reduce((n,item)=>n+item.anchors.length,0);
        const where=item=>item.to==='room'?'room '+item.room:item.to==='gate'?'gate: '+item.room+' checks '+item.path:item.to==='setting'?'asked each run: '+item.setting:item.to==='operator'?'a person does this outside the dungeon: '+item.purpose+'.'+item.need:'left out: '+item.reason;
        const account=el('details',undefined,'workshop-extra');account.open=true;account.dataset.trace='';
        account.append(el('summary',`Every step and rule line in the skill is accounted for · ${count('room')+count('gate')+count('setting')+count('operator')} handled, ${count('dropped')} left out`),el('p','The reading is a keyword first cut. Each line it found goes to a room, to a check, to a run setting, to work a person does outside, or is left out with a reason. A gate is the proposal author saying that the check enforces the line; that is a claim to review.','workshop-hint'));
        for(const item of trace){const row=el('div');row.append(el('p','Line '+item.anchors.map(a=>a.line).join(', line ')+' · '+where(item)),el('pre',item.anchors.map(a=>a.text).join('\n'),'workshop-existing'));account.append(row);}
        panel.append(account);
      }
      panel.append(button('Dismiss workflow proposal',async alive=>{
        const current=workflowScope(record,alive);if(!current())return {};
        const updated=await api('/api/module-builder/workflow-dismiss',payload(record,{proposal_id:pending.proposal_id}));if(!current())return {};
        return {session:updated};
      }));
      if(applied?.proposal_id!==pending.proposal_id)panel.append(button('Create workflow candidate',async alive=>{
        if(!window.dungeonBoardEditor?.isPersisted())throw Error('Save your map changes before creating a workflow candidate. Semantic changes need a fresh plan review; the current map has been kept.');
        const current=workflowScope(record,alive),draft=captureDraft(),windowMap=window.dungeonBoardEditor?.getMap(),windowContent=JSON.stringify(windowMap);await retainDraft(record,draft);if(!current())return {};
        const result=await api('/api/module-builder/workflow-apply',workflowPayload(record,{proposal_id:pending.proposal_id}));if(!current())return {};
        if(result.queued!==false||!result.board?.dungeon_id||result.qualification!=='WORKFLOW_UNTESTED')throw Error('The candidate response is incomplete. Reopen the saved plan before continuing.');
        const updated={...record,workflow_applied:{proposal_id:pending.proposal_id,module_id:result.module_id,board_id:result.board.dungeon_id,revision_id:result.board.revision_id}};
        return {board:result.board,boardCurrent:()=>alive()&&window.dungeonBoardEditor?.getMap()===windowMap&&JSON.stringify(windowMap)===windowContent,session:updated};
      },true));
    }
    main.append(panel);
  }
  const needSource=n=>n.source==='purpose'?n.purpose+'.'+n.output:n.source;
  const needLine=n=>n.source==='setting'
    ?`${n.name} · asked each run: ${n.label} · ${n.type}${n.choices?': '+n.choices.join(', '):''}${n.default===undefined?'':' · default: '+n.default}${n.required?'':' (optional)'}`
    :`${n.name} · ${n.artifact}/${n.format} · ${needSource(n)}${n.required?'':' (optional)'}`;
  const outLine=o=>`${o.name} · ${o.artifact}/${o.format}`;
  function purposeBody(parent,item){
    if(item.quotes?.length)parent.append(el('p','From the skill: '+item.quotes.map(q=>'“'+q.quote+'”').join(' '),'workshop-hint'));
    for(const [title,rows,line] of [['Needs',item.needs,needLine],['Outputs',item.outputs,outLine]])
      if(rows?.length)parent.append(el('p',title+': '+rows.map(line).join('; '),'workshop-hint'));
  }
  async function purposeMutation(record,operation,extra,alive){
    if(!alive())return {};
    await retainDraft(record,captureDraft());if(!alive())return {};
    return {session:await api('/api/module-builder/'+operation,payload(record,extra))};
  }
  function purposesPanel(main,footer,record){
    const pending=record.purpose_proposal,live=pending?.revision===record.revision;
    const purposes=record.purposes||[],active=purposes.filter(p=>p.status!=='dropped');
    const count=status=>purposes.filter(p=>p.status===status).length;
    const panel=el('details',undefined,'workshop-extra');panel.open=true;panel.dataset.purposes='';
    panel.append(el('summary',`Purposes this module serves · ${count('confirmed')} confirmed, ${count('proposed')} proposed`),el('p','Each purpose is one sentence of what a room is for, with the needs it takes and the outputs it produces. One room is planned per confirmed purpose, so change a purpose here rather than rewriting a room later.','workshop-hint'));
    if(live){
      const review=el('section',undefined,'workshop-output-review');review.dataset.purposeReview='';
      review.append(el('h4','Proposed purposes · not applied'),el('p','An agent read the skill and proposed these. They are suggestions to confirm, revise or drop. They are not rooms and grant nothing.','workshop-hint'));
      for(const item of pending.purposes){const card=el('div');card.append(el('strong',item.statement),el('p',item.category,'workshop-hint'));purposeBody(card,item);review.append(card);}
      panel.append(review);
      footer.append(button('Keep current purposes',async alive=>purposeMutation(record,'dismiss-purposes',{proposal_id:pending.proposal_id},alive)),button('Use proposed purposes',async alive=>purposeMutation(record,'accept-purposes',{proposal_id:pending.proposal_id},alive),true));
    }
    for(const item of [...active,...purposes.filter(p=>p.status==='dropped')]){
      const card=el('section',undefined,'workshop-output-review');card.dataset.purposeStatus=item.status;
      card.append(el('h4',item.statement),el('p',`${item.category} · ${item.id} · ${item.status==='confirmed'?'Confirmed':item.status==='proposed'?'Proposed, waiting for you':'Dropped: '+(item.dropped_reason||'')}`));
      purposeBody(card,item);
      if(item.status!=='dropped'){
        if(item.status==='proposed')card.append(button('Confirm purpose',async alive=>purposeMutation(record,'purpose-confirm',{purpose_id:item.id},alive)));
        card.append(button('Revise',()=>{editingPurpose=item.id;purposeDraft=toDraft(item);render();return {render:false};}),button('Drop',async alive=>{const reason=card.querySelector('[data-drop-reason]').value;if(!reason.trim())throw Error('Say why this purpose is dropped; the reason stays in the history.');return purposeMutation(record,'purpose-drop',{purpose_id:item.id,reason},alive);}));
        const why=field(card,'Why is this dropped? It stays in the history.','textarea');why.setAttribute('data-drop-reason','');
      }
      panel.append(card);
    }
    footer.append(button('Add a purpose',()=>{editingPurpose='new';purposeDraft=emptyDraft();render();return {render:false};}));
    main.append(panel);
  }
  const emptyDraft=()=>({id:'',statement:'',category:'',quotes:'',needs:'',outputs:''});
  const lines=text=>text.split('\n').map(s=>s.trim()).filter(Boolean);
  function toDraft(item){
    return {id:item.id,statement:item.statement,category:item.category,quotes:item.quotes.map(q=>q.quote).join('\n'),
      needs:item.needs.map(n=>n.source==='setting'
        ?[n.name,'setting',n.type,n.required?'required':'optional',n.label].concat(n.choices?[n.choices.join(', ')]:[],n.default===undefined?[]:[String(n.default)]).join(' | ')
        :[n.name,n.artifact,n.format,n.required?'required':'optional',needSource(n)].join(' | ')).join('\n'),
      outputs:item.outputs.map(o=>[o.name,o.artifact,o.format].join(' | ')).join('\n')};
  }
  function purposeFromDraft(){
    const parts=text=>lines(text).map(line=>line.split('|').map(s=>s.trim()));
    const needs=parts(purposeDraft.needs).map(p=>{
      if(p.includes(''))throw Error('Each need line needs its parts separated by |, none empty.');
      if(p[1]==='setting'){
        const row={name:p[0],source:'setting',required:p[3]==='required',label:p[4],type:p[2]};
        if(!row.label)throw Error('A setting line is: name | setting | type | required or optional | question | choices separated by commas (enum) | default.');
        if(row.type==='enum'){if(!p[5])throw Error('An enum setting lists its choices, separated by commas.');row.choices=p[5].split(',').map(s=>s.trim()).filter(Boolean);}
        const last=row.type==='enum'?p[6]:p[5];
        if(last!==undefined)row.default=row.type==='integer'?Number(last):row.type==='boolean'?last==='true':last;
        return row;
      }
      if(p.length!==5)throw Error('Each need line needs 5 parts separated by |.');
      const [name,artifact,format,required,source]=p;
      if(source==='supplied'||source==='operator')return {name,artifact,format,required:required==='required',source};
      const [purpose,output]=source.split('.');
      if(required!=='required'||!purpose||!output)throw Error('A need from another purpose is written purpose-id.output-name, and is always required.');
      return {name,artifact,format,required:true,source:'purpose',purpose,output};
    });
    const outputs=parts(purposeDraft.outputs).map(p=>{
      if(p.length!==3||p.includes(''))throw Error('Each output line needs 3 parts separated by |.');
      const [name,artifact,format]=p;return {name,artifact,format};});
    return {id:purposeDraft.id.trim(),statement:purposeDraft.statement,category:purposeDraft.category,quotes:lines(purposeDraft.quotes),needs,outputs};
  }
  function purposeEditor(main,footer,record){
    const existing=editingPurpose!=='new'&&record.purposes.find(p=>p.id===editingPurpose);
    if(editingPurpose!=='new'&&!existing){editingPurpose=null;purposeDraft=null;frontierPanel(main,footer,record);return;}
    main.append(el('h3',existing?'Revise a purpose':'Add a purpose','workshop-question'),el('p','One sentence, one job. If it needs "and", it is two purposes. Needs and outputs go one per line.','workshop-hint'));
    const bind=(control,key)=>{control.oninput=()=>{purposeDraft[key]=control.value;};};
    const wrap=el('label','Short ID (letters, numbers, underscores)','workshop-field'),id=el('input');id.type='text';id.maxLength=64;id.value=purposeDraft.id;id.readOnly=editingPurpose!=='new';id.setAttribute('aria-label','Purpose ID');id.oninput=()=>{purposeDraft.id=id.value;};wrap.append(id);main.append(wrap);
    const statement=field(main,'Purpose, in one sentence','textarea',purposeDraft.statement);statement.maxLength=400;bind(statement,'statement');
    const category=field(main,'Purpose category','select');for(const c of categories)option(category,c,c);category.value=purposeDraft.category;category.onchange=()=>{purposeDraft.category=category.value;};
    const quotes=field(main,'Exact lines from the skill that show this purpose, one per line (optional)','textarea',purposeDraft.quotes);bind(quotes,'quotes');
    const needs=field(main,'Needs, one per line. From outside: name | kind | format | required or optional | supplied, operator, or purpose-id.output-name. Asked each run: name | setting | type | required or optional | question | choices separated by commas (enum) | default','textarea',purposeDraft.needs);bind(needs,'needs');
    main.append(el('p','Kinds: document, filled_form, test_receipt, structured_data, text, other. A need from another purpose must use the same kind and format as that output. Optional needs are only supported when another purpose supplies them.','workshop-hint'));
    const outputs=field(main,'Outputs, one per line: name | kind | format','textarea',purposeDraft.outputs);bind(outputs,'outputs');
    const back=el('button','Back to plan');back.type='button';back.onclick=()=>{editingPurpose=null;purposeDraft=null;render();};
    footer.append(back,button('Save purpose',async alive=>{const update=await purposeMutation(record,'purpose-set',{purpose:purposeFromDraft()},alive);if(update.session){editingPurpose=null;purposeDraft=null;}return update;},true));
  }
  function frontierPanel(main,footer,record){
    if(record.review?.target_module_id)purposesPanel(main,footer,record);
    if(record.question_proposal?.revision===record.revision){agentQuestions(main,footer,record);return;}
    if(!record.nodes.length){main.append(el('h3','Choose a starting point','workshop-question'),el('p','Basic questions cover the result, inputs, boundaries and acceptance. They are a curated starter, not AI-generated questions.','workshop-hint'));
      agentQuestions(main,footer,record);footer.append(button('Use basic planning questions',async()=>({session:await api('/api/module-builder/seed',payload(record))}),true));return;}
    main.append(el('h3',record.frontier.length?`${record.frontier.length} decisions ready now`:'Review the declared plan','workshop-question'));
    const fields=[];
    for(const [index,node] of record.frontier.entries()){
      const section=el('section',undefined,'workshop-output-review');section.append(el('h4',`${index+1}. ${node.question}`));
      const saved=record.draft?.revision===record.revision?record.draft.answers[node.id]:'';
      const answer=field(section,'Your answer','textarea',saved||'');answer.setAttribute('aria-label','Your answer: '+node.question);answer.maxLength=4000;draftFields.push({id:node.id,control:answer});
      if(node.recommendation){section.append(el('p','Suggested: '+node.recommendation,'workshop-hint'));const use=el('button','Use suggestion');use.type='button';use.onclick=()=>{answer.value=node.recommendation;};section.append(use);}
      fields.push({node,answer});main.append(section);
    }
    if(fields.length)footer.append(button('Save answers',async alive=>{
      const values=fields.map(({node,answer})=>({decision_id:node.id,answer:answer.value})).filter(v=>v.answer.trim());if(!values.length)throw Error('Answer at least one ready decision, or save and resume later.');
      let current=record;for(const value of values){if(!alive())break;current=await api('/api/module-builder/answer',payload(current,value));}return {session:current};
    },true));
    if(record.fact_frontier.length){const facts=el('details',undefined,'workshop-extra');facts.open=!record.frontier.length;facts.append(el('summary',`${record.fact_frontier.length} evidence prerequisites`));
      for(const fact of record.fact_frontier)factControls(facts,fact,record);main.append(facts);}
    reviewRows(main,record);
    if(record.review?.target_module_id&&!record.purposes_settled)main.append(el('p','Confirm, revise or drop every proposed purpose above before confirming the design.','workshop-hint'));
    if(record.can_confirm&&!record.confirmed){main.append(el('p','Confirm only the declared decisions below. This does not certify room behavior or authorize execution.','workshop-hint'));footer.append(button('Confirm this design',async()=>({session:await api('/api/module-builder/confirm',payload(record,{review_digest:record.review_digest}))}),true));}
    if(record.confirmed){
      const map=window.dungeonBoardEditor?.getMap(),candidate=record.workflow_applied?.board_id===map?.dungeon_id;
      main.append(el('h3',candidate?'Your connected workflow candidate':'Design confirmed · rooms still need tests','workshop-question'));
      const select=field(main,'Room to refine','select');for(const room of candidate?map.rooms:record.board_rooms)option(select,room.id,room.label);
      if(candidate){
        const current=()=>{if(window.dungeonBoardEditor?.getMap()!==map)throw Error('The selected dungeon changed. Reopen the plan before choosing a room.');};
        footer.append(button('Refine selected room',async()=>{current();window.openDungeonRoomWorkshop(select.value);return {render:false};}),
          button('Test workflow',async()=>{current();return {workflowTest:map.rooms.at(-1).id};},true));
      }else if(map?.dungeon_id===record.board_id&&map?.revision_id===record.board_revision_id){
        footer.append(button('Open Room Workshop',async()=>{const child=await api('/api/module-builder/use-for-room',payload(record,{review_digest:record.review_digest,room_id:select.value}));localStorage.setItem('dungeon-room-workshop-session',child.session_id);return {workshop:child};},true));
      }else main.append(el('p','Open the saved planned source board or its workflow candidate before refining rooms.','workshop-hint'));
    }
    workflowPanel(main,record);
    agentQuestions(main,footer,record);
  }
  function render(){
    draftFields=[];root=el('div',undefined,'room-workshop module-builder');const header=el('header',undefined,'workshop-intro');
    header.append(el('p','MODULE PLANNER','workshop-eyebrow'),el('h2','Plan this module'),el('p',session?`Saved plan for ${session.board_label} · ${Object.keys(session.resolutions).length}/${session.nodes.length} decisions settled`:'Start with the result you want.'));
    const layout=el('div',undefined,'workshop-layout workshop-layout-review'),main=el('div',undefined,'workshop-main'),footer=el('footer',undefined,'workshop-actions');
    const error=el('p',undefined,'workshop-error');error.hidden=true;error.setAttribute('role','alert');main.append(error);
    if(session){const goal=el('details',undefined,'workshop-extra');goal.append(el('summary','Goal and supplied context'),el('p',session.objective));if(session.review.supplied_context)goal.append(el('p',session.review.supplied_context));main.append(goal);evidencePanel(main,session);}
    if(!session)startPanel(main,footer);
    else if(session.source_changed){main.append(el('h3','This plan needs a fresh source review','workshop-question'),el('p','Its saved history remains available. The board, a pinned source or supplied evidence changed.','workshop-hint'));}
    else if(editing)editPanel(main,footer,session);else if(editingPurpose!==null)purposeEditor(main,footer,session);else frontierPanel(main,footer,session);
    footer.prepend(button(session?'Save and close':'Close',async()=>{const record=session;if(record&&draftFields.length)await api('/api/module-builder/draft',payload(record,{answers:Object.fromEntries(draftFields.map(field=>[field.id,field.control.value])),editing_id:editing}));remember();return {close:true};}));layout.append(main);root.append(header,layout,footer);window.dungeonHUD.showPopup('Module planner',root);
  }
  window.importDungeonModuleSource=function(){
    epoch++;busy=false;session=null;editing=null;draftFields=[];root=el('div',undefined,'module-intake-form module-source-import');
    root.append(el('h3','Import a source workflow'),el('p','Store the complete SKILL.md as versioned source data, then plan how it should work. This does not activate its tools.'));
    const error=el('p',undefined,'workshop-error');error.hidden=true;error.setAttribute('role','alert');root.append(error);
    const file=field(root,'Source SKILL.md file','file');file.accept='.md,text/markdown,text/plain';
    root.append(button('Import and plan',async()=>{
      const selected=file.files?.[0];if(!selected||selected.size>32768)throw Error('Choose a markdown source file up to 32 KiB.');
      const markdown=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(await selected.arrayBuffer());
      const imported=await api('/api/module-library/import-markdown',{markdown,source_ref:'upload:'+selected.name});
      return {importedTarget:imported.module_id};
    },true));window.dungeonHUD.showPopup('Import module source',root);
  };
  window.openDungeonModuleBuilder=async function(options={}){
    epoch++;busy=false;editing=null;editingPurpose=null;purposeDraft=null;session=null;target=options.module_id||null;if(options.fresh||target){setup.objective='';setup.context='';}render();
    const saved=!options.fresh&&!target?localStorage.getItem(pointer):null;
    await perform(async()=>saved?{session:await api('/api/doctors/'+encodeURIComponent(saved)),sources:await sourceList()}:{sources:await sourceList()});
  };
})();
