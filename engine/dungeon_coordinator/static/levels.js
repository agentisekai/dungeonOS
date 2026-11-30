'use strict';
(function(){
  const editor=()=>window.dungeonBoardEditor;
  const node=(tag,cls,text)=>{
    const element=document.createElement(tag);
    if(cls)element.className=cls;
    if(text!==undefined)element.textContent=String(text);
    return element;
  };
  const button=(text,action)=>{
    const element=node('button','',text);element.type='button';element.onclick=action;return element;
  };
  const roomLabel=(board,id)=>board.rooms.find(room=>room.id===id)?.label||id;
  async function post(path,payload){
    const response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-Dungeon-Request':'1'},body:JSON.stringify(payload)});
    let result;
    try{result=await response.json();}catch(error){throw Error(`Level request returned an unreadable response (${response.status}).`);}
    if(!response.ok)throw Error(result.error||`Level request failed (${response.status}).`);
    return result;
  }
  function errorLine(content){
    const error=node('p','level-error');error.setAttribute('role','alert');error.hidden=true;content.append(error);
    return error;
  }
  function showError(error,message){error.textContent=message;error.hidden=false;}
  function describeBinding(binding,board){
    if(!binding)return 'Unbound · required before execution';
    if(binding.kind==='starter')return binding.path==='in/task.txt'?'Request text · in/task.txt':`Starter artifact · ${binding.path}`;
    if(binding.kind==='room')return `${roomLabel(board,binding.room_id)} · ${binding.path}`;
    return 'Unsupported binding · choose an available source';
  }
  function producerChoices(board,level){
    const members=new Set(level.room_ids),levels=board.levels||[],choices=[];
    for(const room of board.rooms){
      if(members.has(room.id))continue;
      const owner=levels.find(item=>(item.room_ids||[]).includes(room.id));
      if(room.level_id&&!owner)continue;
      for(const path of room.outputs||[]){
        const exported=owner?.exit_ports?.find(port=>port.room_id===room.id&&port.path===path);
        if(owner&&!exported)continue;
        choices.push({binding:{kind:'room',room_id:room.id,path},
          label:owner?`${owner.label||owner.id} / ${room.label||room.id} · ${path} (exported)`:`${room.label||room.id} · ${path}`});
      }
    }
    return choices.sort((a,b)=>a.label.localeCompare(b.label));
  }
  function entryEditor(board,level,port,choices,content,error){
    const row=node('fieldset','level-port'),legend=node('legend','',port.path);
    row.append(legend,node('p','level-binding',`Current: ${describeBinding(port.binding,board)}`));
    row.append(node('p','level-note',`Required by: ${(port.required_by||[]).map(id=>roomLabel(board,id)).join(', ')}`));
    const sourceLabel=node('label','level-field','Source'),select=node('select');
    const options=[{value:'',label:'Choose a source…'},{value:'request',label:'Request text · in/task.txt'},
      {value:'starter',label:'Another root starter artifact under in/'}];
    choices.forEach((choice,index)=>options.push({value:`producer:${index}`,label:choice.label}));
    for(const item of options){const option=node('option','',item.label);option.value=item.value;select.append(option);}
    sourceLabel.append(select);
    const pathLabel=node('label','level-field','Starter artifact path'),path=node('input');
    path.type='text';path.placeholder='in/reference.txt';path.autocomplete='off';path.spellcheck=false;
    path.value=port.binding?.kind==='starter'&&port.binding.path!=='in/task.txt'?port.binding.path:'in/';
    pathLabel.append(path);
    if(port.binding?.kind==='starter')select.value=port.binding.path==='in/task.txt'?'request':'starter';
    if(port.binding?.kind==='room'){
      const index=choices.findIndex(choice=>choice.binding.room_id===port.binding.room_id&&choice.binding.path===port.binding.path);
      if(index!==-1)select.value=`producer:${index}`;
    }
    const refresh=()=>{pathLabel.hidden=select.value!=='starter';path.required=select.value==='starter';};
    select.onchange=refresh;refresh();
    const save=button('Save binding',async()=>{
      error.hidden=true;
      let binding;
      if(select.value==='request')binding={kind:'starter',path:'in/task.txt'};
      else if(select.value==='starter'){
        const value=path.value.trim(),parts=value.split('/');
        if(parts[0]!=='in'||parts.length<2||parts.some(part=>!part||part==='.'||part==='..')||value.includes('\\')){
          showError(error,'Enter a root starter artifact path under in/, such as in/reference.txt.');path.focus();return;
        }
        binding={kind:'starter',path:value};
      }else if(select.value.startsWith('producer:'))binding=choices[Number(select.value.split(':')[1])]?.binding;
      if(!binding){showError(error,'Choose a source for this required entry.');select.focus();return;}
      const controls=Array.from(content.querySelectorAll('button,input,select'));
      controls.forEach(control=>{control.disabled=true;});
      const selected=editor().selected()?.id;
      try{
        await editor().persist();
        const updated=await post('/api/levels/bind-entry',{level_id:level.id,port_id:port.id,binding,
          board_revision_id:editor().getMap().revision_id});
        await editor().replace(updated,selected);
        window.openDungeonLevel(level.id);
      }catch(failure){showError(error,failure.message);}
      finally{controls.forEach(control=>{control.disabled=false;});}
    });
    save.setAttribute('aria-label',`Save binding for ${port.path}`);
    row.append(sourceLabel,pathLabel,save);return row;
  }
  function acceptance(check){
    const kind=check.kind,expected=check.expected;
    if(kind==='bytes_equal_input'&&typeof expected?.input==='string')return `Output bytes must match the declared input ${expected.input}, including line endings.`;
    if(kind==='json_required_keys'&&Array.isArray(expected))return `JSON object with required fields: ${expected.join(', ')}.`;
    if(kind==='json_subset'&&expected&&typeof expected==='object')return `JSON object matching the required values for fields: ${Object.keys(expected).join(', ')}.`;
    const descriptions={
      json_equals:'JSON must match the independent expected data exactly.',
      text_equals:'Text must match the independent expected text exactly.',
      numeric_equals:'A finite number must match the independently specified result.',
      contains_all:'Text must include every configured required phrase.',
      not_contains:'Text must exclude every configured forbidden phrase.',
      non_empty:'The artifact must meet its configured minimum size.'
    };
    return descriptions[kind]||`Acceptance check: ${String(kind).replaceAll('_',' ')}.`;
  }
  function showExit(board,port){
    const row=node('article','level-port');
    row.append(node('h4','',port.output_contract?.name||port.path),
      node('p','level-note',`${roomLabel(board,port.room_id)} · ${port.path}`));
    const checks=(port.checks||[]).filter(check=>check.path===port.path&&check.kind);
    row.append(node('p',checks.length?'level-checks':'level-missing',
      checks.length?`${checks.length} check${checks.length===1?'':'s'} configured · not verified`:'Acceptance check missing · exit held'));
    if(port.output_contract?.description)row.append(node('p','level-note',port.output_contract.description));
    if(port.output_contract?.criteria)row.append(node('p','level-acceptance',port.output_contract.criteria));
    else for(const check of checks)row.append(node('p','level-acceptance',acceptance(check)));
    const details=node('details','level-technical');
    details.append(node('summary','','Technical details (operator)'),
      node('p','level-note',`Export storage path: ${port.export_path||'Not configured'}`));
    for(const check of port.checks||[])details.append(node('code','level-check',JSON.stringify(check,null,2)));
    row.append(details);
    return row;
  }
  window.openDungeonLevel=function(levelId){
    const board=editor().getMap(),level=board?.levels?.find(item=>item.id===levelId);
    const content=node('div','dungeon-level-panel');
    if(!level){content.append(node('p','level-error','This level is no longer on the current map.'));window.dungeonHUD.showPopup('Level unavailable',content);return;}
    const error=errorLine(content);
    content.append(node('p','level-summary',`${level.room_ids.length} member room${level.room_ids.length===1?'':'s'} · Untested level`),
      node('p','level-note','Configured checks describe acceptance; execution evidence is still required.'),node('h3','','Required entries'));
    const choices=producerChoices(board,level);
    for(const port of level.entry_ports||[])content.append(entryEditor(board,level,port,choices,content,error));
    if(!level.entry_ports?.length)content.append(node('p','level-note','No external entries declared.'));
    content.append(node('h3','','Exported exits'));
    for(const port of level.exit_ports||[])content.append(showExit(board,port));
    if(!level.exit_ports?.length)content.append(node('p','level-missing','No exported exits declared.'));
    content.append(node('h3','','Member rooms'));
    const members=node('div','level-members');
    for(const roomId of level.room_ids){
      const row=node('div','level-member');row.append(node('span','',roomLabel(board,roomId)));
      const open=button('Open room',async()=>{
        try{
          if(editor().selected()?.id!==roomId)await editor().replace(editor().getMap(),roomId);
          window.dungeonHUD.closeAll();await window.openDungeonRoom(roomId);
        }catch(failure){window.openDungeonLevel(level.id);const line=document.querySelector('.dungeon-level-panel .level-error');if(line)showError(line,failure.message);}
      });
      open.setAttribute('aria-label',`Open room ${roomLabel(board,roomId)}`);row.append(open);members.append(row);
    }
    content.append(members);window.dungeonHUD.showPopup(`Level · ${level.label||level.id}`,content);
  };
  let adding=false;
  window.addDungeonModuleLevel=async function(moduleId){
    if(adding)return;
    adding=true;
    const selected=editor().selected()?.id;
    try{
      await editor().persist();
      const result=await post('/api/levels/add',{module_id:moduleId,
        board_revision_id:editor().getMap().revision_id});
      await editor().replace(result.board,selected);
      window.dungeonHUD.closeAll();window.openDungeonLevel(result.level_id);
      return result;
    }catch(failure){
      const content=node('div','dungeon-level-panel'),error=errorLine(content);showError(error,failure.message);
      window.dungeonHUD.showPopup('Level could not be added',content);
    }finally{adding=false;}
  };
})();
