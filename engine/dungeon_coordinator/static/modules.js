'use strict';
(function(){
  const roomCount=n=>n===1?'1 room':`${n} rooms`;
  const $=id=>document.getElementById(id);let items=[],savedBoards=[],page=0,category='',purpose='';
  const el=(tag,text)=>{const n=document.createElement(tag);if(text)n.textContent=text;return n;};
  const action=(text,fn)=>{const b=el('button',text);b.type='button';b.onclick=()=>Promise.resolve().then(fn).catch(error=>{$('modules-status').textContent=error.message;});return b;};
  const search=window.dungeonLibrarySearch;
  const sortName=item=>item.display_name||item.fork_label||item.name;
  const stageName=item=>({SOURCE_BASELINE_UNBOUND:'Original source · needs planning',FORK_UNTESTED:'Custom fork · untested',RECOVERED_REQUIRES_ADAPTER_REVIEW:'Recovered dungeon · needs review',TOOL_BLUEPRINT_UNTESTED:'Tool blueprint · untested',SCRIPT_REQUIRES_TASK_CHECKS:'Script · task checks required'})[item.qualification]||'Source draft · needs review';
  const editionName=item=>(item.display_name||item.fork_label||item.name)+(item.display_version?' v'+item.display_version:'');
  const byline=item=>item.display_author?'by '+item.display_author:'Credit unset';
  async function editEdition(item){
    const body=el('form');body.className='module-edition-form';const fields={};
    for(const [key,label,value,limit] of [['name','Name',item.display_name||item.name,120],['version','Version',item.display_version||'',32],['author','Credited to',item.display_author||'',160],['category','Category',item.category||'General',80]]){
      const input=el('input');input.id='edition-'+key;input.name=key;input.value=value;input.maxLength=limit;
      const caption=el('label',label);caption.htmlFor=input.id;body.append(caption,input);fields[key]=input;
    }
    const note=el('p',`Edition labels refer to implementation ${item.module_id.slice(0,12)}. Original source credits remain available in Rooms.`);body.append(note);
    const status=el('p');status.setAttribute('role','status');const save=el('button','Save edition details');save.type='submit';body.append(status,save);
    body.onsubmit=async event=>{event.preventDefault();save.disabled=true;try{
      const response=await fetch('/api/module-library/presentation',{method:'POST',headers:{'Content-Type':'application/json','X-Dungeon-Request':'1'},body:JSON.stringify({module_id:item.module_id,...Object.fromEntries(Object.entries(fields).map(([key,input])=>[key,input.value]))})});
      const result=await response.json();if(!response.ok)throw Error(result.error);category=result.category;await refresh(false);window.switchDungeonView('triage');
    }catch(error){status.textContent=error.message;}finally{save.disabled=false;}};
    window.dungeonHUD.showPopup('Module edition',body);
  }
  async function openModule(item,roomId){
    if(item.source_baseline){
      const response=await fetch('/api/module-library/'+encodeURIComponent(item.module_id)),source=await response.json();if(!response.ok)throw Error(source.error);
      const body=el('div');body.append(el('p','Original source record · execution remains unbound.'),action('Plan with this source',()=>window.openDungeonModuleBuilder({module_id:item.module_id})));
      const details=el('details');details.append(el('summary','Original source & credits'),el('p',source.source_author+' · '+source.source),el('pre',source.source_markdown));body.append(details);window.dungeonHUD.showPopup(editionName(item),body);return;
    }
    if(item.board_id){$('board-saved-select').value=item.board_id;await $('board-open-saved').onclick();window.switchDungeonView('board');return;}
    await window.dungeonBoardEditor.loadModule(item.module_id,roomId);
    if(roomId)await window.openDungeonRoom(window.dungeonBoardEditor.getMap().rooms[0].id);
  }
  async function roomList(item,review){
    const response=await fetch('/api/module-library/'+item.module_id);const module=await response.json();if(!response.ok)throw Error(module.error);
    const body=el('div');const search=el('input');search.placeholder='Find a room by name, purpose or output';search.setAttribute('aria-label','Find a room');body.append(search);
    body.prepend(el('p',module.module_type==='dungeon'?'Recovered dungeon blueprint. Original work instructions, artifacts and guard sources are retained. Execution adapters and acceptance checks still need review.':'Source draft. Extracted steps require review, input binding and executable acceptance checks before task testing.'));
    const purposeFilter=el('select');purposeFilter.setAttribute('aria-label','Filter rooms by purpose');const all=el('option','All room purposes');all.value='';purposeFilter.append(all);for(const name of module.purpose_categories||[]){const option=el('option',name);option.value=name;purposeFilter.append(option);}body.append(purposeFilter);
    const rows=el('div');rows.className='module-room-list';body.append(rows);let roomPage=0;
    const pager=el('div');pager.className='module-pager';body.append(pager);
    function renderRooms(){
      const filtered=module.rooms.filter(r=>(!purposeFilter.value||r.purpose_category===purposeFilter.value)&&window.dungeonLibrarySearch.matches(r.label+' '+r.purpose_category+' '+window.dungeonLibrarySearch.outputTerms(r.output_artifacts),search.value)).sort((a,b)=>window.dungeonLibrarySearch.compare(a.label,b.label));
      const start=roomPage*8;rows.replaceChildren();
      for(const room of filtered.slice(start,start+8)){
        const b=action(room.label,()=>openModule(item,room.room_id));b.append(el('small',`${room.purpose_category} · ${room.station_id?'Script':'Model'} · Open room →`));b.style.borderLeft=`4px solid ${window.dungeonLibrarySearch.purposeColor(room.purpose_category)}`;
        b.append(el('small','Outputs: '+(room.output_artifacts||[]).map(window.dungeonLibrarySearch.outputSummary).join('; ')));
        for(const artifact of room.output_artifacts||[])if(artifact.interaction_details||artifact.opens_with)b.append(el('small',[artifact.interaction_details,artifact.opens_with?'Open with: '+artifact.opens_with:''].filter(Boolean).join(' · ')));
        for(const artifact of room.output_artifacts||[]){const specs=[artifact.constraints,artifact.language?[artifact.language,artifact.language_version||'version unspecified'].join(' '):'',artifact.style?'Style: '+artifact.style:'',artifact.required_libraries?.length?'Libraries: '+artifact.required_libraries.join(', '):''];if(specs.some(Boolean))b.append(el('small',specs.filter(Boolean).join(' · ')));}
        b.append(el('small',room.readiness?.blockers.length?'Needs configuration · '+room.readiness.blockers[0]:'Contract draft · task performance unverified'));rows.append(b);
        const findings=review?.rooms.find(r=>r.room_id===room.room_id)?.findings;
        if(findings)for(const finding of findings)rows.append(el('p',finding));
      }
      const prev=action('Previous',()=>{roomPage--;renderRooms();});prev.disabled=roomPage===0;
      const next=action('Next',()=>{roomPage++;renderRooms();});next.disabled=start+8>=filtered.length;
      pager.replaceChildren(prev,el('span',`${roomCount(filtered.length)} · ${roomPage+1}/${Math.max(1,Math.ceil(filtered.length/8))}`),next);
    }
    const query=$('modules-search').value;if(module.rooms.some(r=>window.dungeonLibrarySearch.matches(r.label+' '+r.purpose_category+' '+window.dungeonLibrarySearch.outputTerms(r.output_artifacts),query)))search.value=query;
    search.oninput=()=>{roomPage=0;renderRooms();};purposeFilter.onchange=()=>{roomPage=0;renderRooms();};renderRooms();
    const credits=el('details');credits.append(el('summary','Credits & original source'));
    const attribution=el('p',`${module.source_author} · ${module.source}`);attribution.className='module-credit';credits.append(attribution);
    const source=el('pre',module.source_markdown);credits.append(source);body.append(credits);
    body.prepend(el('p',`${editionName(item)} — ${byline(item)} · ${item.category||'General'}`));
    window.dungeonHUD.showPopup(editionName(item),body);
  }
  async function reviewLibrary(){
    const response=await fetch('/api/module-audit'),report=await response.json();if(!response.ok)throw Error(report.error);
    const body=el('div');body.append(el('p',`${report.module_count} modules · ${roomCount(report.module_room_count)} · ${report.board_count} saved boards. Contract review only; task performance is untested.`));
    const search=el('input');search.placeholder='Find a module to review';search.setAttribute('aria-label','Find a module to review');body.append(search);
    const rows=el('div'),pager=el('div');pager.className='module-pager';body.append(rows,pager);let current=0;
    function renderReview(){
      const filtered=report.modules.filter(m=>window.dungeonLibrarySearch.matches(m.name,search.value)).sort((a,b)=>window.dungeonLibrarySearch.compare(a.name,b.name)),start=current*8;rows.replaceChildren();
      for(const module of filtered.slice(start,start+8)){
        rows.append(action(`${module.name} · ${module.rooms.filter(r=>r.findings.length).length}/${module.rooms.length} rooms need review`,()=>roomList(items.find(i=>i.module_id===module.module_id)||module,module)));
      }
      const prev=action('Previous',()=>{current--;renderReview();});prev.disabled=!current;
      const next=action('Next',()=>{current++;renderReview();});next.disabled=start+8>=filtered.length;
      pager.replaceChildren(prev,el('span',`${current+1}/${Math.max(1,Math.ceil(filtered.length/8))}`),next);
    }
    search.oninput=()=>{current=0;renderReview();};renderReview();window.dungeonHUD.showPopup('Module completeness review',body);
  }
  function render(){
    const query=$('modules-search').value;
    const nameRank=item=>search.matches(sortName(item),query)?0:1;
    const filtered=[...items,...savedBoards].filter(i=>(!category||i.category===category)&&(!purpose||(i.room_purposes||[]).includes(purpose))&&search.matches(`${search.outputTerms(i.output_artifacts)} ${i.display_name||''} ${i.display_author||''} ${i.display_version||''} ${i.category||''} ${i.fork_label||''} ${i.name} ${(i.room_purposes||[]).join(' ')} ${i.description||''} ${i.board_id?'Saved dungeon':stageName(i)}`,query)).sort((a,b)=>nameRank(a)-nameRank(b)||search.compare(sortName(a),sortName(b))||search.compare(a.module_id||a.board_id,b.module_id||b.board_id));
    const target=$('modules-items');target.replaceChildren();
    for(const item of filtered){
      const card=el('article');card.className='module-card';
      const title=el('h3',editionName(item));title.title=title.textContent;
      card.append(title,el('p',item.board_id?'Saved dungeon':byline(item)),el('p',`${item.category} · ${roomCount(item.room_count)}${item.board_id?'':' · '+stageName(item)}`));
      const outputs=item.output_artifacts||[];if(outputs.length){const summary=el('details');summary.append(el('summary',`Expected outputs (${outputs.length})`));for(const artifact of outputs)summary.append(el('p',search.outputSummary(artifact)));card.append(summary);}
      if(!item.board_id){const purposes=el('div');purposes.className='purpose-key';for(const name of item.room_purposes||[]){const chip=el('span',name);chip.className='purpose-chip';chip.style.setProperty('--room-purpose',search.purposeColor(name));purposes.append(chip);}card.append(purposes);}
      if(query.trim()&&search.matches(search.outputTerms(item.output_artifacts),query)){const matched=(item.output_artifacts||[]).filter(a=>search.matches(search.outputTerms([a]),query));card.append(el('p','Expected output: '+matched.slice(0,2).map(a=>a.name||a.path).join('; ')+(matched.length>2?` (+${matched.length-2} more)`:'')));}
      const actions=el('div');actions.className='module-actions';actions.append(action(item.board_id?'Open dungeon':'Open',()=>openModule(item)));
      if(item.builtin_tool==='doctor')actions.append(action('Use doctor',()=>window.openDungeonDoctor({scope:item.doctor_scope})));
      if(item.builtin_tool==='room_tester')actions.append(action('Use tester',()=>window.openDungeonRoomTester(window.dungeonBoardEditor.selected()?.id)));
      if(!item.board_id&&!item.source_baseline)actions.append(action('Add as level',()=>window.addDungeonModuleLevel(item.module_id)));
      if(!item.board_id){if(!item.source_baseline)actions.append(action('Rooms',()=>roomList(item)));actions.append(action('Edit details',()=>editEdition(item)));}
      card.append(actions);target.append(card);
    }
    if(!filtered.length)target.append(el('p','No matches. Try another name or choose All categories.'));
    const moduleCount=filtered.filter(i=>!i.board_id).length;
    $('modules-page').textContent=`${moduleCount} modules · ${filtered.length-moduleCount} saved dungeons · A–Z`;
    $('modules-prev').hidden=true;$('modules-next').hidden=true;target.scrollTop=0;
  }
  async function refresh(sync){
    const status=$('modules-status');status.textContent=sync?'Syncing modules…':'Loading modules…';
    try{const response=await fetch('/api/module-library'+(sync?'/refresh':''),sync?{method:'POST',headers:{'Content-Type':'application/json','X-Dungeon-Request':'1'},body:'{}'}:{});
      const data=await response.json();if(!response.ok)throw Error(data.error);items=data.items;page=0;
      const boardsResponse=await fetch('/api/dungeon-map/boards');if(!boardsResponse.ok)throw Error('Saved dungeons could not be loaded');
      savedBoards=(await boardsResponse.json()).boards.map(board=>({...board,name:board.label,category:'Saved Dungeons'}));
      const filter=$('modules-category');filter.replaceChildren();const all=el('option','All categories');all.value='';filter.append(all);for(const name of [...new Set([...(data.categories||[]),'Saved Dungeons'])].sort(search.compare)){const option=el('option',name);option.value=name;filter.append(option);}filter.value=category;
      const purposeSelect=$('modules-purpose');purposeSelect.replaceChildren();const any=el('option','All room purposes');any.value='';purposeSelect.append(any);for(const name of data.purpose_categories||[]){const option=el('option',name);option.value=name;purposeSelect.append(option);}purposeSelect.value=purpose;
      render();status.textContent='Find modules and saved dungeons. Open a map, browse rooms, or edit edition details.';
    }catch(error){status.textContent=error.message;}
  }
  $('modules-search').oninput=()=>{page=0;render();};$('modules-refresh').onclick=()=>refresh(true);
  $('modules-category').onchange=()=>{category=$('modules-category').value;page=0;render();};
  $('modules-purpose').onchange=()=>{purpose=$('modules-purpose').value;render();};
  window.resetModuleCategory=()=>{category='';purpose='';$('modules-purpose').value='';$('modules-category').value='';page=0;render();};
  $('modules-review').onclick=()=>reviewLibrary().catch(error=>{$('modules-status').textContent=error.message;});
  $('modules-prev').onclick=()=>{page--;render();};$('modules-next').onclick=()=>{page++;render();};
  window.refreshModuleLibrary=()=>refresh(false);refresh(false);
})();
