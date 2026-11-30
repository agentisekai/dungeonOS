'use strict';
(function(){
  const editor=()=>window.dungeonBoardEditor;
  const node=(tag,text)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n;};
  const button=(text,action)=>{const b=node('button',text);b.type='button';b.onclick=()=>Promise.resolve().then(action).catch(error=>editor().status(error.message));return b;};
  async function post(path,payload){const response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-Dungeon-Request':'1'},body:JSON.stringify(payload)});const value=await response.json();if(!response.ok)throw Error(value.error);return value;}
  const fields=[['format','Required format','input',32],['kind','Deliverable type','kind'],['interaction','Interaction','interaction'],['language','Code language','input',64],['language_version','Runtime / compiler version','input',64],['checker_version','Lint / checker version','input',64],['required_libraries','Libraries and versions · one per line','list',5151],['required_fields','Required JSON fields · one per line','list',5151],['style','Style / conventions','input',1000],['constraints','Exact output constraints','text',2000],['criteria','Task acceptance description','text',1500]];
  const choices={kind:['','structured_data','text','document','filled_form','test_receipt','other'],interaction:['','static','interactive','editable']};
  const comparable=new Set(fields.map(row=>row[0]));
  function field(parent,definition,value){
    const [key,label,type,limit]=definition,caption=node('label',label),input=node(choices[type]?'select':['text','list'].includes(type)?'textarea':'input');
    input.name=key;input.setAttribute('aria-label',label);input.maxLength=limit||1000;
    if(choices[type])for(const option of choices[type]){const item=node('option',option?option.replaceAll('_',' '):'Any / unspecified');item.value=option;input.append(item);}
    input.value=Array.isArray(value)?value.join('\n'):value&&value!=='unspecified'?value:'';
    caption.append(input);parent.append(caption);return input;
  }
  function requirement(session){
    const result={};for(const [key,input] of Object.entries(session.inputs)){const value=input.value.trim();if(!value)continue;result[key]=['required_libraries','required_fields'].includes(key)?value.split('\n').map(v=>v.trim()).filter(Boolean):value;}
    if(!Object.keys(result).length&&session.query.value.trim())result.query=session.query.value.trim();
    if(!Object.keys(result).length)throw Error('Specify an output format, schema, language, or search phrase.');return result;
  }
  function showError(session,error){session.error.hidden=false;session.error.textContent=error.message||String(error);}
  function details(piece){
    const detail=node('details'),match=piece.match||{};detail.append(node('summary','Why this result?'));
    for(const [key,label] of [['matched','Matches'],['missing','Unknown'],['conflicts','Differs']])for(const evidence of match[key]||[])detail.append(node('p',label+' · '+evidence.field+': '+evidence.reason+' ['+evidence.source+']'));
    const inputs=piece.required_inputs||piece.declared_inputs||[];
    detail.append(node('p','Needs inputs: '+(inputs.join(', ')||'Not established')));
    const gates=Array.isArray(piece.gates)?piece.gates:[];detail.append(node('p','Configured checks: '+(gates.map(g=>g.path+' · '+g.kind).join('; ')||'None established')));
    for(const issue of [...(piece.holds||[]),...(piece.readiness?.blockers||[])])detail.append(node('p','Needs setup: '+issue));
    detail.append(node('p','Source status: '+(piece.qualification||'Unspecified')+'. A declaration match is not tested behavior.'));return detail;
  }
  const equal=(left,right)=>Array.isArray(left)&&Array.isArray(right)&&JSON.stringify(left)===JSON.stringify(right);
  function canBind(session,piece){
    const slot=editor().getMap()?.rooms.find(room=>room.id===session.roomId);
    return slot&&piece.source_kind==='module_room'&&piece.module_id&&piece.status!=='MISMATCH'&&piece.inputs_specified!==false&&equal(slot.inputs,piece.declared_inputs)&&equal(slot.outputs,piece.declared_outputs);
  }
  async function bind(session,piece){
    try{
      session.error.hidden=true;await editor().persist();
      if(editor().getMap().revision_id!==session.revision||editor().getMap().dungeon_id!==session.boardId)throw Error('The slot changed. Reopen this search against its current contract.');
      const result=await post('/api/parts/change',{room_id:session.roomId,action:'bind',module_id:piece.module_id,source_room_id:piece.room_id,board_revision_id:session.revision});
      await editor().replace(result,session.roomId);window.dungeonHUD.closeAll();await window.openDungeonPart(session.roomId);
      editor().status('Bound an untested implementation. Original slot gates remain; test the actual task before using it.');
    }catch(error){showError(session,error);}
  }
  function card(session,piece){
    const row=node('article');row.className='piece-result '+(piece.status==='DECLARED_MATCH'?'piece-declared':'piece-unknown');
    row.append(node('h3',piece.label||piece.room_id||piece.level_id));const output=piece.output||{};
    row.append(node('p',piece.status==='DECLARED_MATCH'?'Declared fit · behavior untested':'Needs specification'),node('p',window.dungeonLibrarySearch.outputSummary(output)));
    if(piece.module_label)row.append(node('p','Module: '+piece.module_label));row.append(details(piece));
    if(canBind(session,piece))row.append(button('Try this implementation · untested',()=>bind(session,piece)));
    else if(session.roomId&&piece.source_kind==='module_room')row.append(node('p','The selected slot needs an explicit input/output adapter before this implementation can be swapped in.'));
    if(piece.kind==='level'&&piece.board_id===editor().getMap()?.dungeon_id)row.append(button('Inspect placed level',()=>window.openDungeonLevel(piece.level_id)));
    return row;
  }
  function render(session){
    session.results.replaceChildren();if(!session.response)return;
    const response=session.response,scope=session.scope.value;
    if(scope==='modules'){
      for(const group of response.module_groups||[]){
        const row=node('article');row.className='piece-result';row.append(node('h3',group.label||group.module_id),node('p','Contains a matching room. The entire module has not been shown to supply this output as its exit.'));
        row.append(button('Inspect matching rooms',()=>{session.scope.value='rooms';session.moduleFilter=group.module_id;render(session);}));
        row.append(button('Add as an untested level',()=>window.addDungeonModuleLevel(group.module_id)));session.results.append(row);
      }
    }else{
      const pieces=(response.pieces||[]).filter(piece=>(scope!=='levels'||piece.kind==='level')&&(scope!=='rooms'||piece.kind==='room')&&(!session.moduleFilter||piece.module_id===session.moduleFilter));
      for(const piece of pieces)session.results.append(card(session,piece));
      if(session.moduleFilter)session.results.prepend(button('Show all matching rooms',()=>{session.moduleFilter=null;render(session);}));
    }
    if(!session.results.children.length)session.results.append(node('p','No matching pieces in this view. Broaden the search or specify a missing capability.'));
    if(response.missing_capability)session.results.prepend(node('p','No complete declared match was established. A new specification, adapter or generator may be needed.'));
    if(response.diagnostics?.length){const diagnostics=node('details');diagnostics.append(node('summary','Search coverage and limits'));for(const issue of response.diagnostics)diagnostics.append(node('p',typeof issue==='string'?issue:JSON.stringify(issue)));session.results.append(diagnostics);}
  }
  async function search(session){
    const version=++session.request;session.error.hidden=true;session.search.disabled=true;session.status.textContent='Finding declared outputs…';
    try{const response=await post('/api/pieces/find',{required:requirement(session),query:session.query.value.trim(),limit:30});
      if(version!==session.request||!session.body.isConnected)return;session.response=response;session.moduleFilter=null;render(session);session.status.textContent=(response.pieces||[]).length+' output candidates · declarations require task testing';
    }catch(error){if(version===session.request)showError(session,error);}finally{if(version===session.request)session.search.disabled=false;}
  }
  window.openDungeonOutputFinder=async function(context){
    const map=editor().getMap(),room=map?.rooms.find(item=>item.id===context?.room_id),path=context?.output_path||room?.outputs?.[0],base=room?.output_contracts?.[path]||{};
    const session={roomId:room?.id,boardId:map?.dungeon_id,revision:map?.revision_id,request:0,inputs:{}};
    session.body=node('div');session.body.className='output-finder dungeon-level-panel';session.body.append(node('p','Define the needed result. Search compares declarations; it does not install, run, qualify or automatically swap a piece.'));
    if(room)session.body.append(node('p','Slot: '+room.label+' · '+path+'. Original gates remain authoritative.'));
    const form=node('form'),label=node('label','Optional name / purpose search');session.query=node('input');session.query.type='search';session.query.maxLength=512;session.query.setAttribute('aria-label','Optional name / purpose search');session.query.value=base.name||'';label.append(session.query);form.append(label);
    const grid=node('div');grid.className='piece-fields';const advanced=node('details');advanced.append(node('summary','Code, schema, style and other constraints'));
    for(const definition of fields)session.inputs[definition[0]]=field(['format','kind','interaction'].includes(definition[0])?grid:advanced,definition,base[definition[0]]);
    form.append(grid,advanced);session.search=node('button','Find a fitting piece');session.search.type='submit';form.append(session.search);form.onsubmit=event=>{event.preventDefault();search(session);};
    session.error=node('p');session.error.className='level-error';session.error.hidden=true;session.error.setAttribute('role','alert');session.status=node('p');session.status.setAttribute('role','status');
    const scopeLabel=node('label','Search view');session.scope=node('select');session.scope.setAttribute('aria-label','Search view');for(const [value,text] of [['all','All pieces'],['rooms','Rooms'],['modules','Modules containing matching rooms'],['levels','Placed multiquests / levels']]){const option=node('option',text);option.value=value;session.scope.append(option);}scopeLabel.append(session.scope);session.scope.onchange=()=>{session.moduleFilter=null;render(session);};
    session.results=node('div');session.results.className='piece-results';session.body.append(form,session.error,session.status,scopeLabel,session.results);window.dungeonHUD.showPopup('Find a piece',session.body);
    if(Object.keys(base).some(key=>comparable.has(key)&&base[key]&&base[key]!=='unspecified'))await search(session);else session.inputs.format.focus();
  };
})();
