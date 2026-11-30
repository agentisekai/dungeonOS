'use strict';
(function(){
  const editor=()=>window.dungeonBoardEditor;
  const roles=['intake','retrieve','plan','produce','verify','guard','review','route','deliver','retro','unspecified'];
  const purposeRoles={'Intake & Clarification':'intake','Research & Retrieval':'retrieve','Planning':'plan',
    'Build':'produce','Transform':'produce','Validation & Testing':'verify','Review & Audit':'review','Security & Scope':'guard',
    'Delivery & Packaging':'deliver','Diagnosis & Repair':'review','Routing & Orchestration':'route',
    'Learning & Retrospective':'retro'};
  const nativeGates=new Set(['scope-guard','security-shield']);
  let generation=0,changing=false;
  function node(tag,cls,text){
    const element=document.createElement(tag);
    if(cls)element.className=cls;
    if(text!==undefined)element.textContent=String(text);
    return element;
  }
  function button(text,action){
    const control=node('button','',text);control.type='button';control.onclick=action;return control;
  }
  async function api(path,payload){
    const response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-Dungeon-Request':'1'},
      body:JSON.stringify(payload)});
    let value;
    try{value=await response.json();}catch(failure){throw Error(`Part request returned an unreadable response (${response.status}).`);}
    if(!response.ok)throw Error(value.error||`Part request failed (${response.status}).`);
    return value;
  }
  function gateFor(room){return room.gate_station_id||(nativeGates.has(room.station_id)?room.station_id:null);}
  function suggestedRole(room){
    if(nativeGates.has(room.station_id))return 'guard';
    return purposeRoles[room.purpose_category]||'unspecified';
  }
  function currentRole(room){return roles.includes(room.workflow_role)?room.workflow_role:suggestedRole(room);}
  function executorLabel(room){
    return room.station_id?`Native script · ${room.station_id}`:'Local model';
  }
  function showFailure(error,failure){error.hidden=false;error.textContent=failure.message||String(failure);}
  async function change(roomId,action,extra,content,error){
    if(changing)return;
    changing=true;error.hidden=true;
    const controls=Array.from(content.querySelectorAll('button,input,select'));
    controls.forEach(control=>{control.disabled=true;});
    try{
      await editor().persist();
      const board=await api('/api/parts/change',{room_id:roomId,action,...extra,
        board_revision_id:editor().getMap().revision_id});
      await editor().replace(board,roomId);
      await window.openDungeonPart(roomId);
      editor().status(action==='clear'?'Part is UNBOUND. Execution is held.':
        action==='role'?'Workflow role saved.':'Implementation selected. The slot’s original acceptance checks still require verification.');
    }catch(failure){showFailure(error,failure);}
    finally{changing=false;controls.forEach(control=>{control.disabled=false;});}
  }
  function contracts(room,content){
    const detail=node('details','level-technical');detail.append(node('summary','','Slot contract'));
    const inputs=room.inputs,outputs=room.outputs;
    detail.append(node('p','level-note',`Inputs: ${Array.isArray(inputs)?inputs.join(', ')||'None declared':'Not explicitly declared'}`),
      node('p','level-note',`Outputs: ${Array.isArray(outputs)?outputs.join(', ')||'None declared':'Not explicitly declared'}`));
    const checks=Array.isArray(room.checks)?room.checks.length:0;
    detail.append(node('p','level-note',`${checks} original acceptance check${checks===1?'':'s'} retained. A replacement does not establish a pass.`));
    content.append(detail);
  }
  function roleEditor(room,content,error){
    const section=node('fieldset','level-port');section.append(node('legend','','Workflow role'));
    const field=node('label','level-field','Role in this workflow'),select=node('select');
    select.id='part-workflow-role';
    for(const role of roles){const option=node('option','',role[0].toUpperCase()+role.slice(1));option.value=role;select.append(option);}
    select.value=currentRole(room);field.append(select);section.append(field);
    const suggested=!room.workflow_role||room.workflow_role_origin==='suggested';
    section.append(node('p','level-note',suggested?'Suggested role · save to choose it.':'Operator-selected role.'),
      node('p','level-note','Role describes intent. Guard and verify roles do not grant tools or establish policy enforcement.'),
      button('Save role',()=>change(room.id,'role',{role:select.value},content,error)));
    content.append(section);
  }
  function implementation(room,content,error){
    const unbound=room.implementation_state==='UNBOUND',requiredGate=gateFor(room);
    const section=node('fieldset','level-port');section.append(node('legend','','Implementation'));
    const state=node('p',unbound?'level-missing':'level-note',unbound?
      'UNBOUND · Blank part · execution held':'Implementation selected · acceptance still requires verification');
    state.id='part-implementation-state';section.append(state,
      node('p','level-note',`${unbound?'Saved implementation':'Executor'}: ${executorLabel(room)}`));
    if(requiredGate)section.append(node('p','level-missing',
      'Required native evidence gate. Replacement must retain this verifier; a model cannot replace it.'));
    if(unbound){
      section.append(node('p','level-note','The previous implementation, connections and acceptance checks are retained.'),
        button('Restore saved implementation',()=>change(room.id,'restore',{},content,error)));
    }else section.append(button('Clear implementation',()=>change(room.id,'clear',{},content,error)));
    content.append(section);return requiredGate;
  }
  function candidateSearch(room,requiredGate,content,error,token){
    const section=node('section','level-port');section.append(node('h3','','Compatible replacements'),
      node('p','level-note','Choose a room with the same ordered inputs and outputs. Original slot checks remain in force; each replacement is an untested fork.'));
    const form=node('form','level-field'),field=node('label','level-field','Find a replacement'),query=node('input');
    query.type='search';query.placeholder='Search room or module name';query.autocomplete='off';field.append(query);
    const search=node('button','','Search');search.type='submit';form.append(field,search);
    const status=node('p','level-note');status.setAttribute('role','status');status.setAttribute('aria-live','polite');
    const list=node('div','level-members');list.setAttribute('aria-label','Compatible replacement rooms');
    section.append(form,status,list);content.append(section);
    let request=0;
    async function load(){
      const version=++request;status.textContent='Finding compatible rooms…';search.disabled=true;
      try{
        const result=await api('/api/parts/candidates',{room_id:room.id,query:query.value.trim()});
        if(token!==generation||version!==request||!content.isConnected)return;
        list.replaceChildren();
        const candidates=(result.candidates||[]).filter(candidate=>!requiredGate||candidate.executor==='script');
        const visible=candidates.slice(0,40);
        status.textContent=candidates.length?`${candidates.length} compatible room${candidates.length===1?'':'s'}${candidates.length>40?' · Showing the first 40; narrow the search to find another.':''}`:
          'No compatible replacements found. Try another search; different inputs or outputs need an explicit adapter.';
        for(const candidate of visible){
          const row=node('article','level-member'),description=node('div');
          description.append(node('strong','',candidate.label||candidate.room_id),
            node('p','level-note',`${candidate.module_label||'Module'} · ${candidate.executor==='unbound'?'Unbound':candidate.executor==='script'?'Native script':'Local model'}`));
          const blockers=Array.isArray(candidate.readiness?.blockers)?candidate.readiness.blockers:[];
          if(blockers.length)description.append(node('p','level-note',blockers.join(' ')));
          const choose=button('Use this implementation',()=>change(room.id,'bind',
            {module_id:candidate.module_id,source_room_id:candidate.room_id},content,error));
          choose.setAttribute('aria-label',`Use ${candidate.label||candidate.room_id} from ${candidate.module_label||'module'}`);
          row.append(description,choose);list.append(row);
        }
      }catch(failure){if(token===generation&&version===request&&content.isConnected){status.textContent='Replacement search failed.';showFailure(error,failure);}}
      finally{if(version===request)search.disabled=false;}
    }
    form.onsubmit=event=>{event.preventDefault();if(!changing)load();};
    return load;
  }
  window.openDungeonPart=async function(roomId){
    const token=++generation;
    try{
      await editor().persist();
      if(token!==generation)return;
      const room=editor().getMap()?.rooms?.find(item=>item.id===roomId),content=node('div','dungeon-part-panel dungeon-level-panel');
      if(!room){content.append(node('p','level-error','This room is no longer on the current map.'));window.dungeonHUD.showPopup('Part unavailable',content);return;}
      const error=node('p','level-error');error.hidden=true;error.setAttribute('role','alert');content.append(error,
        node('p','level-note',`Purpose: ${room.purpose_category||'Unclassified'}`));
      if(room.purpose)content.append(node('p','level-note',room.purpose));
      roleEditor(room,content,error);
      const requiredGate=implementation(room,content,error);
      contracts(room,content);
      content.append(button('Find a piece by required output…',()=>window.openDungeonOutputFinder({room_id:room.id})));
      const load=candidateSearch(room,requiredGate,content,error,token);
      content.append(button('Open room details',async()=>{
        try{window.dungeonHUD.closeAll();await window.openDungeonRoom(room.id);}
        catch(failure){editor().status(failure.message);}
      }));
      window.dungeonHUD.showPopup(`Module part · ${room.label||room.id}`,content);
      await load();
    }catch(failure){editor().status(failure.message);}
  };
  const menu=document.querySelector('.hud-room-more');
  if(menu){
    const open=button('Module part…',()=>{
      const selected=editor().selected();
      if(selected)window.openDungeonPart(selected.id);
      else editor().status('Select a room to configure its module part.');
    });
    open.id='rd-module-part';menu.append(open);
  }
})();
