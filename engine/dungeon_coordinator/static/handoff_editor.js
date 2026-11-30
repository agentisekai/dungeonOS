'use strict';
(function(){
  const $=id=>document.getElementById(id),editor=()=>window.dungeonBoardEditor;
  const el=(tag,text)=>{const n=document.createElement(tag);if(text)n.textContent=text;return n;};
  const button=(text,fn)=>{const b=el('button',text);b.type='button';b.onclick=()=>Promise.resolve().then(fn).catch(e=>editor().status(e.message));return b;};
  async function api(path,payload){const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-Dungeon-Request':'1'},body:JSON.stringify(payload)});const result=await r.json();if(!r.ok)throw Error(result.error);return result;}
  const kinds={unspecified:'Choose a deliverable type',structured_data:'Structured data',text:'Text',document:'Document',filled_form:'Filled form',test_receipt:'Test / audit receipt',other:'Other artifact'};
  const states={unspecified:'Choose the required state',present:'File present',complete:'Complete',filled:'Required fields filled',checks_passed:'Configured checks must pass',validated:'Validated',reviewed:'Reviewed'};
  const interactions={unspecified:'Interaction unspecified',static:'Static / read-only artifact',interactive:'Interactive (view, filter, navigate)',editable:'Editable (changes underlying content)'};
  const outputCards=new Map();
  let contractRoom,activePaths=[],counter=0;
  function field(parent,key,label,value,options){
    const input=el(options?'select':['description','criteria','interaction_details','constraints','required_libraries'].includes(key)?'textarea':'input');input.id='output-field-'+(++counter);input.value=value||'';
    if(options){for(const [v,text] of Object.entries(options)){const option=el('option',text);option.value=v;input.append(option);}input.value=value||'unspecified';}
    input.maxLength=({name:160,criteria:1500,format:32,opens_with:500,constraints:2000,required_libraries:5151,language:64,language_version:64,checker_version:64})[key]||1000;
    const caption=el('label',label);caption.htmlFor=input.id;parent.append(caption,input);return input;
  }
  function makeOutputCard(room,path){
    const base=room.output_contracts?.[path]||{},card=el('details');card.className='room-output-card';card.open=!base.name||!base.kind||base.kind==='unspecified';
    card.append(el('summary',`${base.name||'Specify this output'} · ${path}`));const inputs={};
    card.append(button('Find a piece for this output…',async()=>{await window.saveDungeonRoom();await window.openDungeonOutputFinder({room_id:room.id,output_path:path});}));
    inputs.name=field(card,'name','Deliverable name',base.name);
    inputs.description=field(card,'description','What it contains',base.description);
    inputs.format=field(card,'format','Delivered format (e.g. SVG, HTML, PDF, JSON)',base.format);
    inputs.interaction=field(card,'interaction','How the user can use it',base.interaction,interactions);
    inputs.interaction_details=field(card,'interaction_details','Supported actions (e.g. zoom, filter, edit dates)',base.interaction_details);
    inputs.opens_with=field(card,'opens_with','Open or run with / required software',base.opens_with);
    inputs.constraints=field(card,'constraints','Exact output requirements (dimensions, language, schema, etc.)',base.constraints);
    inputs.style=field(card,'style','Style / coding conventions',base.style);
    const code=el('details');code.open=Boolean(base.language||base.required_libraries?.length||/\.(py|js|mjs|cjs|ts|tsx|jsx)$/i.test(path));code.append(el('summary','Code language, versions, libraries & lint'));
    inputs.language=field(code,'language','Code language (if applicable)',base.language);
    inputs.language_version=field(code,'language_version','Required runtime / compiler version (exact, e.g. 3.12 or 22.1)',base.language_version);
    inputs.lint_profile=field(code,'lint_profile','Code check before acceptance gate',base.lint_profile||'auto',{auto:'Automatic syntax check for supported code formats',ruff:'Python · Ruff lint (checker required)',node_check:'JavaScript · Node syntax check (checker required)',tsc:'TypeScript · compiler check (checker required)'});
    inputs.checker_version=field(code,'checker_version','Required lint / checker version (optional exact version)',base.checker_version);
    inputs.required_libraries=field(code,'required_libraries','Libraries the delivered code must use (one package and version per line)',(base.required_libraries||[]).join('\n'));card.append(code);
    card.append(el('small','A filename does not prove format or interaction. These declarations need matching acceptance checks.'));
    card.append(el('small','Code library requirements describe the delivered code. Runner dependencies must be available in its execution environment; declaring a library does not install it.'));
    inputs.kind=field(card,'kind','Deliverable type',base.kind,kinds);
    inputs.required_state=field(card,'required_state','Required completion state',base.required_state,states);
    inputs.criteria=field(card,'criteria','Acceptance condition',base.criteria);
    const consumers=editor().getMap().rooms.filter(r=>(r.depends_on||[]).includes(`${room.id}.${path}`));card.append(el('p',consumers.length?'Sent to: '+consumers.map(r=>r.label).join(', '):'No downstream room is connected.'));
    const initial=Object.fromEntries(Object.entries(inputs).map(([key,input])=>[key,input.value]));
    return {card,base,inputs,initial};
  }
  window.renderRoomContracts=room=>{
    contractRoom=room;outputCards.clear();activePaths=[];
    $('rd-output-contracts').replaceChildren(button('Specify from checks & scripts…',()=>window.reviewDungeonHandoffs(room.id)));
    window.syncRoomContracts(room.outputs);
  };
  window.syncRoomContracts=outputs=>{
    if(!contractRoom)return;
    const target=$('rd-output-contracts'),paths=new Set(outputs);
    // Detach removed cards so restoring a path restores that exact draft.
    for(const path of activePaths){if(!paths.has(path))outputCards.get(path).card.remove();}
    let next=target.firstElementChild.nextElementSibling;
    for(const path of paths){
      if(!outputCards.has(path))outputCards.set(path,makeOutputCard(contractRoom,path));
      const {card}=outputCards.get(path);
      if(card===next)next=next.nextElementSibling;
      else target.insertBefore(card,next);
    }
    activePaths=[...paths];
  };
  const inputValue=(key,value)=>key==='required_libraries'?value.split('\n').map(v=>v.trim()).filter(Boolean):value;
  window.readRoomContracts=outputs=>{
    window.syncRoomContracts(outputs);
    const contracts=[];
    for(const path of activePaths){
      const {base,inputs,initial}=outputCards.get(path);
      const contract={...base};
      for(const [key,input] of Object.entries(inputs)){
        if(input.value!==initial[key])contract[key]=inputValue(key,input.value);
      }
      if(Object.keys(contract).length)contracts.push([path,contract]);
    }
    return Object.fromEntries(contracts);
  };
  window.reviewDungeonHandoffs=async roomId=>{
    if(roomId&&!$('room-drawer').hidden)await window.saveDungeonRoom();else await editor().persist();
    const proposal=await api('/api/handoffs/propose',roomId?{room_id:roomId}:{}),body=el('div');body.className='handoff-review';
    body.append(el('p','Exact output files and acceptance checks stay fixed. These suggestions fill missing descriptions from existing evidence.'));
    for(const row of proposal.outputs){
      const item=el('article');item.className='handoff-proposal';item.append(el('h3',row.contract.name||'Decision needed: '+row.path),el('p',`${row.room_label} → ${row.recipients.join(', ')||'no downstream room'} · ${row.path}`));
      item.append(el('p',`${kinds[row.contract.kind||'unspecified']} · ${row.format} · ${states[row.contract.required_state||'unspecified']}`));
      if(row.contract.description)item.append(el('p',row.contract.description));
      if(row.contract.criteria)item.append(el('p',row.contract.criteria));
      if(row.shape)item.append(el('p','Enforced shape: '+row.shape.type+(row.shape.required?' · required fields: '+row.shape.required.join(', '):'')));
      for(const issue of row.unresolved)item.append(el('p','Needs a decision: '+issue));
      item.append(el('small',Object.keys(row.changes).length?'Suggested missing fields: '+Object.keys(row.changes).join(', '):'Existing description retained.'));body.append(item);
    }
    const status=el('p');status.setAttribute('role','status');const count=proposal.outputs.filter(r=>Object.keys(r.changes).length).length;
    const apply=button(`Apply descriptions to ${count} outputs`,async()=>{
      apply.disabled=true;try{const result=await api('/api/handoffs/apply',{proposal_id:proposal.proposal_id,room_id:roomId||null});await editor().replace(result.board,roomId);window.dungeonHUD.closeAll();
        if(roomId){await window.openDungeonRoom(roomId);window.dungeonHUD.showRoomTab('Contract');}
        editor().status(`Output descriptions saved. ${result.unresolved.length} outputs still need decisions; checks and output paths are unchanged.`);
      }catch(e){status.textContent=e.message;apply.disabled=false;}
    });apply.disabled=!count;body.append(status,apply);window.dungeonHUD.showPopup('Specify room outputs',body);
  };
})();
