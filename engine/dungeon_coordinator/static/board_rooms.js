'use strict';
(function(){
  const $=id=>document.getElementById(id);
  const editor=()=>window.dungeonBoardEditor;
  let openedId=null,wire=null,opening=null,currentNode=null,routeSteps=1,scripts=[],modelDraft='',roomEpoch=0,nextEpoch=0;const visits={};
  async function api(path,data){
    const response=await fetch(path,data?{method:'POST',headers:{'Content-Type':'application/json','X-Dungeon-Request':'1'},body:JSON.stringify(data)}:{});
    const result=await response.json();if(!response.ok)throw Error(result.error||'Request failed');return result;
  }
  const paths=value=>value.split(',').map(p=>p.trim()).filter(Boolean);
  function renderResearchQuestions(saved=null){
    const root=$('rd-research-inputs'),panel=$('rd-research');
    const values=saved??Object.fromEntries([...root.querySelectorAll('textarea')].map(input=>[input.dataset.path,input.value]));
    const markdown=[...new Set(paths($('rd-inputs').value).filter(path=>/^in\/.*\.md$/i.test(path)))];
    panel.hidden=$('rd-executor').value!=='station'||!markdown.length;
    if(saved)panel.open=markdown.some(path=>Boolean(saved[path]));
    root.replaceChildren();
    for(const path of markdown){
      const label=document.createElement('label'),input=document.createElement('textarea');
      label.textContent='Research question for '+path;
      input.dataset.path=path;input.maxLength=400;input.value=values[path]||'';
      label.append(input);root.append(label);
    }
  }
  function roomInputContracts(existing,inputs){
    const contracts=Object.fromEntries(Object.entries(existing?.input_contracts||{})
      .filter(([path])=>inputs.includes(path)).map(([path,value])=>[path,{...value}]));
    for(const field of $('rd-research-inputs').querySelectorAll('textarea')){
      const path=field.dataset.path,question=field.value.trim();
      if(!inputs.includes(path))continue;
      if(question)contracts[path]={...contracts[path],research_question:question};
      else if(contracts[path])delete contracts[path].research_question;
    }
    return contracts;
  }
  function changes(){
    const checks=JSON.parse($('rd-checks').value||'[]'),outputs=paths($('rd-outputs').value);
    const existing=editor().getMap().rooms.find(r=>r.id===openedId);
    const inputs=paths($('rd-inputs').value);
    const [stationId,digest]=$('rd-script').value.split('|');
    const executor=$('rd-executor').value==='station'?{mode:'station',station_id:stationId,sha256:digest}:{mode:'model',model:$('rd-model').value};
    return {label:$('rd-label').value,purpose:$('rd-purpose').value,purpose_category:$('rd-purpose-category').value,purpose_category_origin:'operator',executor,
      model_instructions:executor.mode==='model'?$('rd-mission').value:modelDraft,
      instructions:$('rd-mission').value,mission:$('rd-mission').value,
      description:$('rd-description').value,data_classification:$('rd-data-classification').value,inputs,
      input_contracts:roomInputContracts(existing,inputs),
      outputs,output_contracts:window.readRoomContracts?window.readRoomContracts(outputs):
        Object.fromEntries(Object.entries(existing?.output_contracts||{}).filter(([path])=>outputs.includes(path))),
      checks,exit_gate:$('rd-exit-gate').value};
  }
  function connectionList(id,edges){
    const target=$(id);target.replaceChildren();
    for(const edge of edges){
      const line=document.createElement('button');line.type='button';
      const label=id=>editor().getMap().rooms.find(r=>r.id===id)?.label||id;
      line.textContent=`${label(edge.from_id)} → ${label(edge.to_id)} · ${edge.artifact}`;
      line.onclick=()=>window.openDungeonWire(edge.from_id,edge.to_id,edge.dep_spec);target.append(line);
    }
    if(!edges.length)target.textContent='No connections.';
  }
  function invalidateRoomOpen(){roomEpoch++;nextEpoch++;opening=null;}
  function mapBinding(){
    const map=editor().getMap(),id=map?.dungeon_id,revision=map?.revision_id,content=JSON.stringify(map);
    return ()=>editor().getMap()===map&&map?.dungeon_id===id&&map?.revision_id===revision&&JSON.stringify(map)===content;
  }
  function fillRoomPurpose(detail,purposes){
    const room=detail.room;
      $('rd-title').textContent=room.label||room.id;
      $('rd-citation').textContent=`Origin: ${room.source_skill||room.skill} · ${room.source_author||'Unspecified'} · ${room.source_path||''}`;
      $('rd-label').value=room.label||room.id;
      $('rd-purpose-category').replaceChildren();
      for(const name of purposes.purpose_categories){const option=document.createElement('option');option.value=name;option.textContent=name;$('rd-purpose-category').append(option);}
      $('rd-purpose-category').value=room.purpose_category;
      const gate=['scope-guard','security-shield'].includes(room.station_id);const briefing=$('rd-gate-briefing');briefing.hidden=!gate;
      if(gate){briefing.replaceChildren();for(const text of ['CHECK · Evidence gate',room.exit_gate||'Acceptance conditions need configuration.',`Inspects: ${(detail.readiness.inputs||[]).join(', ')}`, 'PASS: all configured checks pass. FAIL: output is held. Missing evidence holds execution. Review the Routes tab for configured recovery choices; route preview does not execute them.']){const line=document.createElement('p');line.textContent=text;briefing.append(line);}}
      $('rd-purpose-category').style.borderColor=window.dungeonLibrarySearch.purposeColor(room.purpose_category);
      document.querySelector('label[for="rd-purpose-category"]').textContent='Room purpose category'+(room.purpose_category_origin==='suggested'?' · suggested':room.purpose_category_origin==='needs_recategorization'?' · choose Build or Transform':'');
      $('rd-purpose-category').title=room.purpose_category_origin==='suggested'?'Suggested from room name/purpose; review before saving':'Operator selected purpose';
      $('rd-purpose').value=detail.readiness.purpose||room.description||room.id;
      $('rd-description').value=room.description||'';
      $('rd-source-skill').value=room.source_skill||room.skill||'';
      $('rd-source-author').value=room.source_author||'';
      $('rd-mission').value=detail.readiness.mission;
      $('rd-mission').readOnly=Boolean(room.station_id);
      modelDraft=room.model_instructions||(!room.station_id?detail.readiness.mission:'');
      $('rd-executor').disabled=Boolean(room.gate_station_id);$('rd-script').disabled=Boolean(room.gate_station_id);
      $('rd-executor').value=room.station_id?'station':'model';
      $('rd-script').replaceChildren();
      for(const script of scripts){const option=document.createElement('option');option.value=`${script.station_id}|${script.sha256}`;option.textContent=`${script.label} · ${script.sha256.slice(0,8)}`;$('rd-script').append(option);}
      if(room.station_id){const current=scripts.find(s=>s.station_id===room.station_id),digest=room.implementation_sha256||current?.sha256;
        if(digest&&current?.sha256!==digest){const old=document.createElement('option');old.value=`${room.station_id}|${digest}`;old.textContent=`Archived version ${digest.slice(0,8)} · unavailable`;$('rd-script').append(old);}
        $('rd-script').value=`${room.station_id}|${digest}`;}
      $('rd-script').hidden=!room.station_id;document.querySelector('label[for="rd-script"]').hidden=!room.station_id;
      $('rd-mission').placeholder='Describe the action, required inputs and deliverable. Put acceptance conditions in Contract.';
  }
  function fillRoomEvidence(detail){
    const room=detail.room;
      $('rd-capability').textContent=detail.readiness.capability;
      $('rd-readiness').textContent=detail.readiness.blockers.join(' ')||'Draft — independent acceptance checks and supplied inputs are still required.';
      $('rd-readiness').classList.toggle('needs-configuration',detail.readiness.blockers.length>0);
      document.querySelector('label[for="rd-mission"]').textContent=room.station_id?'Script operation (fixed version)':'Work instructions';
      $('rd-inputs').value=detail.readiness.inputs.join(', ');
      renderResearchQuestions(Object.fromEntries(Object.entries(room.input_contracts||{})
        .map(([path,contract])=>[path,contract.research_question])));
      $('rd-data-classification').value=room.data_classification||'local-only';
      $('rd-outputs').value=room.outputs.join(', ');
      $('rd-exit-gate').value=room.exit_gate||'';
      $('rd-checks').value=JSON.stringify(room.checks||[],null,2);
      if(window.renderRoomContracts)window.renderRoomContracts(room);
      const qualifications={FORK_UNTESTED:'Untested fork',IMPORTED_UNTESTED:'Not tested yet',IMPORTED_SOURCE_CHANGED:'Source review needed',idle:'Not tested yet',pass:'Checks passed',fail:'Checks failed',warn:'Review needed'};
      const state=room.qualification||room.telemetry?.status;
      $('rd-status-pill').textContent=qualifications[state]||state||'Not tested yet';
      $('rd-failure-panel').hidden=!detail.has_failure;
      $('rd-failure-summary').textContent=detail.failure_summary||'';
      $('rd-failure-list').textContent=JSON.stringify(detail.conversion_records,null,2);
      $('rd-rules').textContent=JSON.stringify({progression:detail.progression,candidate_rules:detail.candidate_rules},null,2);
      $('rd-events').textContent=JSON.stringify({jobs:detail.job_events,pathfinder:detail.pathfinder_steps},null,2);
      connectionList('rd-incoming',detail.incoming_edges);connectionList('rd-outgoing',detail.outgoing_edges);
      $('rd-library-fork').disabled=false;
      $('rd-library-fork').title='Save this adaptation as an independent reusable room module';
      currentNode=room.decision_node_id||(room.module_id&&room.module_room_id?`${room.module_id}:${room.module_room_id}`:null);
      if(currentNode&&!visits[currentNode])visits[currentNode]=1;
  }
  window.openDungeonRoom=async function(roomId){
    if(opening===roomId)return;
    const token=++roomEpoch,initialId=editor().getMap()?.dungeon_id;opening=roomId;
    let sameMap=()=>editor().getMap()?.dungeon_id===initialId;
    const current=()=>token===roomEpoch&&opening===roomId&&sameMap();
    editor().status('Opening room…');
    try{
      await editor().persist();if(!current())return;sameMap=mapBinding();
      const [detail,registry,purposes]=await Promise.all([api('/api/dungeon-map/room/'+encodeURIComponent(roomId)),api('/api/stations'),api('/api/room-categories')]);
      if(!current()||detail.room.id!==roomId)return;
      await window.dungeonModelConnections.bindRoom(detail.room,current);if(!current())return;
      editor().selectRoom(detail.room.id);if(!current())return;
      scripts=registry.stations;openedId=detail.room.id;$('room-drawer').dataset.roomId=openedId;
      fillRoomPurpose(detail,purposes);fillRoomEvidence(detail);
      window.dungeonRoomOverview?.render(detail);
      $('room-drawer').hidden=false;
      await showNext().catch(error=>{if(current())$('rd-next-status').textContent=error.message;});if(!current()||$('room-drawer').hidden)return;
      $('room-drawer').scrollIntoView({block:'start'});
      editor().status('Room open · '+(detail.room.label||detail.room.id));
      window.dungeonBoardEditor?.focusRoom?.(detail.room.id,false);
    }catch(error){if(current())editor().status(error.message);}finally{if(token===roomEpoch)opening=null;}
  };
  function retainCurrentEdit(){if(opening){invalidateRoomOpen();editor().status('Room selection canceled · your current edits are retained.');}}
  $('room-drawer').addEventListener('input',retainCurrentEdit);
  $('room-drawer').addEventListener('change',retainCurrentEdit);
  $('rd-inputs').addEventListener('change',()=>renderResearchQuestions());
  $('rd-outputs').addEventListener('change',()=>window.syncRoomContracts?.(paths($('rd-outputs').value)));
  new MutationObserver(()=>{if($('room-drawer').hidden)invalidateRoomOpen();}).observe($('room-drawer'),{attributes:true,attributeFilter:['hidden']});
  document.addEventListener('dungeon-popup-changed',invalidateRoomOpen);
  document.addEventListener('dungeon-board-updated',()=>{nextEpoch++;});
  document.addEventListener('keydown',event=>{if(event.key==='Escape')invalidateRoomOpen();});
  function changeExecutor(){
    const scripted=$('rd-executor').value==='station';
    $('rd-model-binding').hidden=scripted;
    renderResearchQuestions();
    if(scripted&&!$('rd-mission').readOnly)modelDraft=$('rd-mission').value;
    $('rd-script').hidden=!scripted;document.querySelector('label[for="rd-script"]').hidden=!scripted;
    $('rd-mission').readOnly=scripted;
    document.querySelector('label[for="rd-mission"]').textContent=scripted?'Script operation (fixed version)':'Work instructions';
    const script=scripts.find(s=>s.station_id===$('rd-script').value.split('|')[0]);
    $('rd-mission').value=scripted?(script?.description||'Select a registered script'):modelDraft;
    $('rd-capability').textContent=scripted?'Pinned offline script. Its code defines the operation.':'Selected model → declared artifact files.';
    $('rd-readiness').textContent='Inputs, outputs and acceptance checks are preserved. Save to validate this implementation binding.';
  }
  $('rd-purpose-category').onchange=()=>{$('rd-purpose-category').style.borderColor=window.dungeonLibrarySearch.purposeColor($('rd-purpose-category').value);};
  $('rd-executor').onchange=changeExecutor;$('rd-script').onchange=()=>{if($('rd-executor').value==='station')changeExecutor();};
  async function showNext(){
    const target=$('rd-next-options'),token=++nextEpoch,roomToken=roomEpoch,roomId=openedId,nodeId=currentNode,sameMap=mapBinding(),outcome=$('rd-outcome').value;target.replaceChildren();
    const current=()=>token===nextEpoch&&roomToken===roomEpoch&&roomId===openedId&&nodeId===currentNode&&sameMap()&&!$('room-drawer').hidden&&outcome===$('rd-outcome').value;
    if(!currentNode){$('rd-next-status').textContent='Save this room as a module to add cross-dungeon transitions. Existing board connections remain available below.';return;}
    const result=await api('/api/room-web/next',{node_id:currentNode,outcome,visits});if(!current())return;
    editor().showDecisionPreview(result.options.filter(o=>o.connection_type==='outcome'),$('rd-outcome').value);
    const endings={WORKFLOW_EXIT_REQUIRES_ACCEPTANCE:'End of this module. Review exit checks or add a next-room branch.',HOLD_FOR_REPAIR:'Retry limit reached. Hold for repair or choose another recovery room.',REQUEST_EVIDENCE_BEFORE_CONTINUING:'Retrieve missing evidence, then return here. Add a retrieval-room branch below.',HOLD_FOR_DATA_CONTRACT:'A connection expects an undeclared output. Fix the data handoff before continuing.'};
    $('rd-next-status').textContent=endings[result.terminal]||(result.options.length&&result.options.every(o=>o.connection_type==='artifact')?`Data fan-out: all ${result.options.length} recipients require this room’s declared output.`:'Conditional route: review the condition before following. Preview only.');
    for(const option of result.options){
      const button=document.createElement('button');button.type='button';
      button.textContent=`${option.connection_type==='artifact'?'Data → ':option.loop_back?'↩ ':''}${option.label} — ${option.condition}`;button.title=option.condition;
      button.onclick=async()=>{
        try{
          if(routeSteps>=24)throw Error('Route preview reached its 24-step limit. Review before starting a new route.');
          routeSteps++;visits[option.node_id]=(visits[option.node_id]||0)+1;
          const nextId=await editor().visitDecision(option);
          await window.openDungeonRoom(nextId);
        }catch(error){editor().status(error.message);}
      };target.append(button);
    }
    for(const blocked of result.blocked_by_visit_limit){const note=document.createElement('p');note.textContent=`Visit limit reached: ${blocked.label}.`;target.append(note);}
  }
  $('rd-route-reset').onclick=()=>{for(const key of Object.keys(visits))delete visits[key];if(currentNode)visits[currentNode]=1;routeSteps=1;showNext().catch(error=>editor().status(error.message));};
  $('rd-outcome').onchange=()=>showNext().catch(error=>editor().status(error.message));
  $('rd-next-find').onclick=async()=>{
    try{const result=await api('/api/room-web/search',{query:$('rd-next-search').value});$('rd-next-target').replaceChildren();
      for(const room of result.rooms){const option=document.createElement('option');option.value=room.node_id;option.textContent=`${room.label} · ${room.purpose_category} · ${room.executor==='unbound'?'Unbound':room.executor==='script'?'Script':'Model'} · ${(room.output_artifacts||[]).map(a=>a.name||a.path).join(', ')} · ${room.readiness?.blockers.length?'needs setup':'untested'} · ${room.module_label}`;$('rd-next-target').append(option);}
    }catch(error){editor().status(error.message);}
  };
  $('rd-next-save').onclick=async()=>{
    try{if(!currentNode)throw Error('Save this room as a library module before adding global branches.');
      await api('/api/room-web/transition',{from_node:currentNode,to_node:$('rd-next-target').value,outcome:$('rd-outcome').value,max_visits:Number($('rd-next-limit').value),condition:$('rd-next-condition').value});
      await showNext();editor().status('Saved conditional next-room branch.');
    }catch(error){editor().status(error.message);}
  };
  async function persistRoom(roomId,updated){
    const map=editor().getMap(),first=map.rooms.find(room=>room.id===roomId)?.outputs[0];
    if(first===updated.outputs[0])return editor().saveRoom(roomId,updated);
    if(map.rooms.some(room=>!(room.dependency_only||[]).includes(roomId)&&
      (room.depends_on||[]).some(dep=>dep.trim()===roomId))){
      throw Error('The first output is used by an implicit artifact connection. Disconnect it in Routes or keep the original first output.');
    }
    if(!map.rooms.some(room=>(room.depends_on||[]).includes(`${roomId}.${first}`)))return editor().saveRoom(roomId,updated);
    // The shared room save retargets exact first-output wires. Keep those expectations for explicit repair.
    const current=mapBinding(),rooms=map.rooms.map(room=>room.id===roomId?{...room,...updated}:room);
    const saved=await api('/api/dungeon-map',{...map,rooms});
    if(!current())throw Error('Saved room changes to the earlier dungeon. Your current dungeon remains open.');
    await editor().replace(saved,roomId);
  }
  async function saveRoom(){
    const roomId=openedId;if(!roomId)return;
    const updated=changes();await persistRoom(roomId,updated);
    if(openedId===roomId)$('rd-title').textContent=updated.label;
    editor().status(`Saved ${updated.label}; purpose, instructions, artifacts and checks retained.`);
  }
  $('b-open-room').onclick=()=>{const room=editor().selected();if(room)window.openDungeonRoom(room.id);};
  $('b-fix-failure').onclick=$('b-open-room').onclick;
  $('rd-close').onclick=()=>{invalidateRoomOpen();$('room-drawer').hidden=true;};
  window.saveDungeonRoom=saveRoom;
  $('rd-save').onclick=()=>saveRoom().catch(error=>editor().status(error.message));
  $('rd-fork').onclick=async()=>{
    try{
      const {mission,description,exit_gate,model_instructions,data_classification,...adaptation}=changes();
      const board=await api('/api/dungeon-map/fork-room',{room_id:openedId,...adaptation});
      await editor().replace(board);await window.openDungeonRoom(board.rooms[0].id);
      editor().status(`Forked ${board.label} as local-only. Original room and board retained.`);
    }catch(error){editor().status(error.message);}
  };
  $('rd-library-fork').onclick=async()=>{
    try{
      const original=editor().getMap().rooms.find(r=>r.id===openedId);
      const {mission,description,exit_gate,model_instructions,data_classification,...adaptation}=changes();
      const module=await api('/api/module-library/from-board-room',{room_id:original.id,...adaptation});
      const forkedId=await editor().placeRoom(module.module_id,null,original.id);await window.openDungeonRoom(forkedId);
      if(window.refreshModuleLibrary)await window.refreshModuleLibrary();
      editor().status(`Saved reusable room fork ${module.fork_label} as local-only. Original module retained.`);
    }catch(error){editor().status(error.message);}
  };
  $('rd-test').onclick=async()=>{
    try{await saveRoom();$('room-drawer').hidden=true;$('b-test-input').scrollIntoView({block:'center'});$('b-test-input').focus();editor().status('Supply the real task prompt and acceptance check, then select Test This Room.');}
    catch(error){editor().status(error.message);}
  };
  $('rd-add-guard').onclick=()=>{editor().status('Use Recovery Branches in the room inspector to add a specific recovery room.');$('b-next-fail').scrollIntoView({block:'center'});};
  $('rd-record-fix').onclick=$('rd-test').onclick;
  window.openDungeonWire=function(from,to,dep){
    const target=editor().getMap().rooms.find(r=>r.id===to);
    if(!dep.includes('.')&&(target.dependency_only||[]).includes(from)){
      if((target.entry_binding_controls||[]).includes(from)&&target.level_id)return window.openDungeonLevel(target.level_id);
      const body=document.createElement('p');body.textContent='The previous room must complete before this room runs. This connection transfers no file; data inputs are bound separately.';
      return window.dungeonHUD.showPopup('Completion prerequisite',body);
    }
    wire={from,to,dep};
    const detail=(editor().getMap().edge_details||[]).find(e=>e.from_id===from&&e.to_id===to)||{};
    $('wire-inspector').hidden=false;$('w-title').textContent=`${editor().getMap().rooms.find(r=>r.id===from)?.label||from} → ${editor().getMap().rooms.find(r=>r.id===to)?.label||to}`;
    $('w-badge').textContent='DATA HANDOFF · all connected recipients';
    const source=editor().getMap().rooms.find(r=>r.id===from);
    const path=dep.includes('.')?dep.slice(from.length+1):source.outputs[0];
    const handoff=detail.handoff||source.output_contracts?.[path]||{};
    $('w-explanation').textContent=handoff.name||'Expected deliverable has not been specified.';
    $('w-kind').value=handoff.kind||'unspecified';$('w-deliverable').value=handoff.name==='Deliverable not specified'?'':handoff.name||'';
    $('w-artifact').value=path;$('w-state').value=handoff.required_state||'unspecified';$('w-criteria').value=handoff.criteria||'';
    $('w-verification').textContent=handoff.declared===false?'This connection expects an output the producer has not declared.':handoff.verification||'Acceptance checks not configured';
    $('w-traffic').textContent=`${detail.attempts||0} attempts · ${detail.passes||0} passes · ${detail.rollbacks||0} rollbacks`;
    $('w-purpose').value=editor().getMap().edge_meta?.[`${from}->${to}`]?.purpose||'';
    $('w-note').value=editor().getMap().edge_meta?.[`${from}->${to}`]?.explanation||'';
    $('w-failure-box').hidden=!detail.failure_hint;$('w-failure-text').textContent=detail.failure_hint||'';
    $('wire-inspector').scrollIntoView({block:'center'});
    document.dispatchEvent(new CustomEvent('dungeon-wire-opened',{detail:handoff}));
  };
  $('w-open-target').onclick=()=>{if(wire)window.openDungeonRoom(wire.to);};
  $('w-save').onclick=async()=>{
    if(!wire)return;
    try{
      await editor().saveHandoff(wire.from,wire.to,wire.dep,{path:$('w-artifact').value,kind:$('w-kind').value,name:$('w-deliverable').value,required_state:$('w-state').value,criteria:$('w-criteria').value});
      const dep=`${wire.from}.${$('w-artifact').value.trim()}`;
      window.openDungeonWire(wire.from,wire.to,dep);
    }
    catch(error){editor().status(error.message);$('w-verification').textContent=error.message;}
  };
  $('w-disconnect').onclick=async()=>{
    if(!wire)return;
    const room=editor().getMap().rooms.find(r=>r.id===wire.to);
    try{await editor().saveRoom(room.id,{depends_on:room.depends_on.filter(dep=>dep!==wire.dep)});$('wire-inspector').hidden=true;editor().status('Disconnected selected wire.');}
    catch(error){editor().status(error.message);}
  };
})();
