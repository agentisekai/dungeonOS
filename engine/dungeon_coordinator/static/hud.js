'use strict';
(function(){
  const $=id=>document.getElementById(id);
  const node=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text)n.textContent=text;return n;};
  const button=(text,fn,cls)=>{const n=node('button',cls,text);n.type='button';if(text==='×')n.setAttribute('aria-label','Close window');n.onclick=()=>Promise.resolve().then(fn).catch(error=>window.dungeonBoardEditor?.status(error.message));return n;};
  const board=$('board-view'),room=$('room-drawer'),wire=$('wire-inspector');
  document.body.classList.add('game-mode');document.documentElement.classList.add('game-shell');
  const storage=node('div','hud-storage');storage.hidden=true;document.body.append(storage);
  const pathfinderPanel=$('pf-panel');if(pathfinderPanel)storage.append(pathfinderPanel);
  const shade=node('div','hud-shade');shade.hidden=true;document.body.append(shade);
  const hud=node('div','game-hud');
  const brand=button('Dungeon OS',()=>toggleMenu('main'),'hud-brand');
  const title=node('span','hud-map-title','Dungeon Builder');title.id='hud-map-title';
  const menuButton=button('Menu ▾',()=>toggleMenu('main'),'hud-menu-button hud-main-menu-button');
  const modulesButton=button('Modules ▾',()=>window.switchDungeonView('triage'),'hud-menu-button hud-modules-button');
  const buildButton=button('Build ▾',()=>toggleMenu('build'),'hud-menu-button');
  const spacer=node('span','hud-spacer');
  const save=button('Save',()=> $('board-save').click(),'hud-save');
  const run=button('Run',()=> $('board-compile').click(),'hud-run');
  hud.append(brand,title,menuButton,modulesButton,buildButton,spacer,save,run);document.body.append(hud);
  const menu=node('div','hud-menu');menu.hidden=true;menu.id='hud-menu';document.body.append(menu);
  const overlay=node('section','hud-overlay');overlay.hidden=true;overlay.setAttribute('role','dialog');overlay.setAttribute('aria-modal','true');
  const overlayHead=node('div','hud-window-head'),overlayTitle=node('h2','','Modules');
  const overlayBody=node('div','hud-overlay-body');overlayHead.append(overlayTitle,button('×',closeOverlay,'hud-close'));
  overlay.append(overlayHead,overlayBody);document.body.append(overlay);
  let parked=null;
  function closeOverlay(notify=true){if(parked){if(parked.id||parked.dataset.keepInStorage)storage.append(parked);else parked.remove();parked=null;}overlay.hidden=true;updateShade();if(notify)document.dispatchEvent(new CustomEvent('dungeon-popup-changed',{detail:{content:null}}));}
  function showPopup(title,content){
    closeOverlay(false);room.hidden=true;wire.hidden=true;menu.hidden=true;
    overlay.classList.toggle('hud-compact',content.classList.contains('module-intake-form')||['Test Room','Add Branch','Saved Maps','Dungeon request','Request needs configuration','Module edition'].includes(title));
    overlay.classList.toggle('hud-diagnostic',title.endsWith(' Doctor')||title==='Specify room outputs'||title==='Room Tester'||title==='Room workshop');
    overlay.classList.toggle('hud-chat',title==='Fox');
    parked=content;overlayTitle.textContent=title;overlayBody.replaceChildren(content);content.hidden=false;
    overlay.hidden=false;updateShade();document.dispatchEvent(new CustomEvent('dungeon-popup-changed',{detail:{content}}));
  }
  function updateShade(){shade.hidden=overlay.hidden&&room.hidden&&wire.hidden;}
  function closeAll(){closeOverlay();room.hidden=true;wire.hidden=true;menu.hidden=true;updateShade();}
  shade.onclick=closeAll;
  const oldSwitch=window.switchDungeonView;
  window.switchDungeonView=function(view){
    if(view==='board'){oldSwitch('board');closeOverlay();menu.hidden=true;return;}
    oldSwitch(view);board.hidden=false;
    if(view==='triage'&&window.refreshModuleLibrary)window.refreshModuleLibrary();
    const captions={run:'Run & Queue',designer:'Dungeon Designer',phases:'Phase Library',topologies:'Routes & Verification',triage:'Modules'};
    const content=view==='designer'&&!$('draft-review').hidden?$('draft-review'):$(view+'-view');
    showPopup(view==='designer'&&!$('draft-review').hidden?'Review Dungeon':captions[view]||view,content);
  };
  function action(label,id){return button(label,()=>{menu.hidden=true;$(id).click();});}
  function toggleMenu(kind){
    if(!menu.hidden&&menu.dataset.kind===kind){menu.hidden=true;return;}
    menu.replaceChildren();menu.dataset.kind=kind;
    if(kind==='build'){
      menu.append(button('Plan a module…',()=>window.openDungeonModuleBuilder()),button('New module plan…',()=>window.openDungeonModuleBuilder({fresh:true})),button('Find a piece…',()=>window.openDungeonOutputFinder()),button('Levels / multiquest modules…',()=>window.listDungeonLevels()),button('Specify outputs…',()=>window.reviewDungeonHandoffs()),button('Dungeon Doctor…',()=>window.openDungeonDoctor({scope:'dungeon'})),button('Level Doctor…',()=>window.openDungeonDoctor({scope:'level'})),button('Resume Doctor…',()=>document.getElementById('resume-doctor-interview').click()),action('＋ Add room','board-add'),button('Center dungeon',()=>{menu.hidden=true;window.dungeonBoardEditor.center();}),button('Saved maps…',()=>showPopup('Saved Maps',savedMaps)),button('Import SKILL.md…',()=>window.importDungeonModuleSource()),button('Script library…',()=>{window.resetModuleCategory();$('modules-search').value='Script · ';window.switchDungeonView('triage');$('modules-search').dispatchEvent(new Event('input'));}),action('Arrange rooms','board-layout'),action('Fork this map','board-fork'));
      const presets=node('details');presets.append(node('summary','','Map presets'));
      for(const [name,id] of [['Strict TDD','board-preset-tdd'],['Fast Path','board-preset-fast'],['Legacy Rescue','board-preset-rescue'],['Dr. Zero','board-preset-drzero']])presets.append(action(name,id));menu.append(presets);
    }else{
      menu.append(button('Try a native starter…',()=>{menu.hidden=true;window.openDungeonStarter();}),button('Model connections…',()=>{menu.hidden=true;window.openDungeonModelConnections();}),button('Fox',()=>{menu.hidden=true;window.openDungeonChat();}));
      for(const [name,view] of [['Dungeon Builder','board'],['Modules','triage'],['Run & Queue','run'],['Dungeon Designer','designer'],['Routes & Verification','topologies'],['Phase Library','phases']])menu.append(button(name,()=>{menu.hidden=true;window.switchDungeonView(view);}));
      if(pathfinderPanel)menu.append(button('Pathfinder…',()=>showPopup('Pathfinder',pathfinderPanel)));
    }
    menu.style.left=Math.max(10,Math.min(window.innerWidth-230,(kind==='build'?buildButton:menuButton).getBoundingClientRect().left))+'px';menu.hidden=false;
  }
  const savedMaps=node('div','hud-saved-maps'),savedSearch=node('input'),savedCount=node('p');
  savedMaps.dataset.keepInStorage='true';
  savedSearch.id='saved-map-search';savedSearch.placeholder='Find a saved dungeon…';savedSearch.setAttribute('aria-label','Find a saved dungeon');
  const savedSelect=$('board-saved-select');savedSelect.size=8;
  function filterSaved(){
    let count=0;for(const option of savedSelect.options){option.hidden=!window.dungeonLibrarySearch.matches(option.textContent,savedSearch.value);if(!option.hidden)count++;}
    const current=savedSelect.selectedOptions[0];if(!current||current.hidden)savedSelect.value=Array.from(savedSelect.options).find(o=>!o.hidden)?.value||'';
    $('board-open-saved').disabled=!count;savedCount.textContent=count?`${count} saved dungeons · A–Z`:'No saved dungeons match. Try another name.';
  }
  savedSearch.oninput=filterSaved;savedSelect.addEventListener('boards-refreshed',filterSaved);
  savedSelect.ondblclick=()=>{if(savedSelect.value)$('board-open-saved').click();};
  savedSelect.onkeydown=event=>{if(event.key==='Enter'&&savedSelect.value){event.preventDefault();$('board-open-saved').click();}};
  savedSearch.onkeydown=event=>{if(event.key==='ArrowDown'){event.preventDefault();savedSelect.focus();}if(event.key==='Enter'&&savedSelect.value){event.preventDefault();$('board-open-saved').click();}};
  savedMaps.append(savedSearch,savedCount,savedSelect,$('board-open-saved'));storage.append(savedMaps);

  const openSaved=$('board-open-saved').onclick;$('board-open-saved').onclick=async event=>{await openSaved(event);if(window.dungeonBoardEditor.getMap().dungeon_id===$('board-saved-select').value)closeOverlay();};
  const conversion=$('skill-conversion');conversion.open=true;storage.append(conversion);
  const camera=node('div','hud-camera');camera.append($('board-zoom-out'),$('board-zoom-pct'),$('board-zoom-in'),$('board-zoom-fit'));document.body.append(camera);
  $('board-zoom-out').textContent='−';$('board-zoom-in').textContent='+';$('board-zoom-fit').textContent='Fit';
  $('board-zoom-fit').title='Fit all rooms and gates';$('board-zoom-fit').setAttribute('aria-label','Fit entire dungeon');
  const focus=button('Focus',()=>window.dungeonBoardEditor.focusRoom());focus.setAttribute('aria-label','Focus room');focus.title='Show the selected room or gate at a readable size';camera.append(focus);
  const viewSwitch=button('',()=>{const mode=window.dungeonBoardEditor.setView(window.dungeonBoardEditor.getView()==='dungeon'?'graph':'dungeon');paintView(mode);},'hud-view-switch');
  function paintView(mode){viewSwitch.textContent=mode==='dungeon'?'Graph':'Dungeon';viewSwitch.setAttribute('aria-pressed',String(mode==='dungeon'));viewSwitch.title=mode==='dungeon'?'Show the professional graph view':'Show rooms as RPG locations with their loot';}
  paintView(window.dungeonBoardEditor?.getView?.()||'graph');camera.append(viewSwitch);
  const roomNavigation=node('div','hud-room-navigation');roomNavigation.hidden=true;roomNavigation.setAttribute('aria-label','Browse rooms on the map');
  let focusedRoomId=null;
  const previous=button('‹',()=>window.dungeonBoardEditor.browseRoom(-1)),next=button('›',()=>window.dungeonBoardEditor.browseRoom(1));
  previous.setAttribute('aria-label','Previous room on map');next.setAttribute('aria-label','Next room on map');
  const openFocused=button('',()=>{if(focusedRoomId)window.openDungeonRoom(focusedRoomId);},'hud-focused-room');
  roomNavigation.append(previous,openFocused,next);document.body.append(roomNavigation);
  document.addEventListener('dungeon-camera-changed',event=>{
    const state=event.detail;focus.disabled=!state.count;focusedRoomId=state.room_id;
    roomNavigation.hidden=state.mode!=='room'||!state.room_id;
    previous.disabled=state.index<=0;next.disabled=state.index>=state.count-1;
    openFocused.textContent=`${state.is_gate?'Gate':'Room'} ${state.index+1}/${state.count} · ${state.label||''}`;
    openFocused.title=state.label||'';openFocused.setAttribute('aria-label',`Open focused ${state.is_gate?'gate':'room'}: ${state.label||''}`);
  });
  const key=node('div','hud-link-key');
  const keyButton=button('● Data · all   ◇ Outcome   ⤴ No join',()=>{
    const content=node('div','connection-key');
    for(const [heading,copy] of [['Room · rectangle','Performs work using declared inputs and produces a deliverable.'],['Evidence gate · diamond','Checks supplied evidence using a configured offline station. Pass criteria describe acceptance, not the work prompt.'],['Data handoff','A declared artifact goes to every connected recipient. All incoming prerequisites must be ready.'],['Outcome route','A conditional choice follows pass, fail or missing evidence. A gate signal and a delivered file are different things.'],['Crossing without a connection','An arc hops over the other line. A dot marks an actual attached port, not a crossing.']]){content.append(node('h3','',heading),node('p','',copy));}
    content.append(node('h3','','Purpose colors · executor badges'));const colors=node('div','purpose-key');
    for(const [name,color] of Object.entries(window.dungeonLibrarySearch.purposeColors)){const label=node('span','purpose-chip',name);label.style.setProperty('--room-purpose',color);colors.append(label);}content.append(colors,node('p','','Color identifies purpose for both script and model rooms. S = script, M = model. A CHECK diamond tests evidence; a dashed outcome line is a routing choice. Neither color nor executor badge means a room passed.'));
    showPopup('Connection Key',content);
  });key.append(keyButton);document.body.append(key);
  const hint=node('div','hud-hint');hint.append($('board-status'));document.body.append(hint);
  const roomHead=room.querySelector('.section-head');roomHead.className='hud-window-head';
  roomHead.querySelector('.draft-actions').className='hud-room-head-actions';$('rd-close').textContent='×';$('rd-close').className='hud-close';$('rd-close').setAttribute('aria-label','Close room');
  const tabs=node('div','hud-tabs'),tabBody=node('div','hud-room-body'),panels={};
  for(const name of ['Overview','Under the hood','Purpose','Contract','Routes','Results']){
    const panel=node('div','hud-room-tab');panel.dataset.tab=name;panel.hidden=name!=='Overview';panels[name]=panel;tabBody.append(panel);
    const tab=button(name,()=>showTab(name));tab.dataset.tab=name;tab.setAttribute('aria-selected',String(name==='Overview'));tabs.append(tab);
  }
  {const overview=node('div','room-overview');overview.id='rd-overview';panels.Overview.append(overview);
   const hood=node('div','room-under-hood');hood.id='rd-under-hood';panels['Under the hood'].append(hood);}
  let activeTab='Overview';
  function showTab(name){activeTab=name;for(const [key,panel] of Object.entries(panels))panel.hidden=key!==name;for(const tab of tabs.children)tab.setAttribute('aria-selected',String(tab.dataset.tab===name));}
  function field(id,panel){const control=$(id);if(!control)return;const label=document.querySelector(`label[for="${id}"]`);if(label)panel.append(label);panel.append(control);}
  const gateBriefing=node('div','gate-briefing');gateBriefing.id='rd-gate-briefing';gateBriefing.hidden=true;panels.Purpose.append(gateBriefing,$('rd-capability'),$('rd-readiness'));
  for(const id of ['rd-label','rd-purpose-category','rd-purpose','rd-executor','rd-model-binding','rd-script','rd-mission'])field(id,panels.Purpose);
  for(const id of ['rd-data-policy','rd-inputs','rd-research','rd-outputs','rd-output-contracts','rd-exit-gate','rd-checks'])field(id,panels.Contract);
  const right=room.querySelector('.workspace>div:last-child');
  const routeStart=right.querySelector('h4');let current=routeStart.nextSibling;
  while(current&&!(current.nodeType===1&&current.tagName==='H4')){const next=current.nextSibling;panels.Routes.append(current);current=next;}
  for(const id of ['rd-incoming','rd-outgoing']){
    const details=node('details','hud-data-links');details.append(node('summary','',id==='rd-incoming'?'Incoming connections':'Outgoing connections'),$(id));panels.Routes.append(details);
  }
  panels.Results.append($('rd-status-pill'),$('rd-failure-panel'));
  for(const [caption,id] of [['Recent results','rd-events'],['Verification rules','rd-rules']]){
    const details=node('details');details.append(node('summary','',caption),$(id));panels.Results.append(details);
  }
  const empty=node('p','hud-result-note','Results appear here after a room is tested.');panels.Results.prepend(empty);
  const branch=panels.Routes.querySelector('details');
  const branchBody=node('div','hud-branch-editor');branchBody.dataset.keepInStorage='true';
  while(branch.children.length>1)branchBody.append(branch.children[1]);
  branch.replaceWith(button('＋ Add next-room branch',()=>showPopup('Add Branch',branchBody),'hud-add-branch'));
  storage.append(branchBody);
  const saveBranch=$('rd-next-save').onclick;
  $('rd-next-save').onclick=async()=>{await saveBranch();if($('board-status').textContent.includes('Saved conditional')){closeOverlay();const selected=window.dungeonBoardEditor.selected();if(selected){await window.openDungeonRoom(selected.id);showTab('Routes');}}};
  const footer=node('div','hud-room-footer');
  $('rd-fork').textContent='Fork room';$('rd-library-fork').textContent='Save as module';$('rd-save').textContent='Save';$('rd-test').textContent='Test';
  $('rd-fork').textContent='Fork as local room';$('rd-library-fork').textContent='Fork room';
  const more=node('details','hud-room-more');more.append(node('summary','','⋯'),$('rd-fork'),$('rd-test'));
  footer.append(more,$('rd-save'),$('rd-library-fork'));
  const status=$('rd-status');status.className='hud-room-status';
  const leftovers=room.querySelector('.workspace');storage.append(leftovers);
  room.replaceChildren(roomHead,tabs,tabBody,status,footer);document.body.append(room);room.className='hud-room-window';room.setAttribute('role','dialog');room.setAttribute('aria-modal','true');room.setAttribute('aria-labelledby','rd-title');
  const test=node('div','hud-test-room');test.dataset.keepInStorage='true';
  for(const id of ['b-test-input','b-test-kind','b-test-expected','b-test-template'])field(id,test);
  test.append($('b-apply-template'),$('b-test-room'));storage.append(test);
  $('rd-test').onclick=async()=>{try{await window.saveDungeonRoom();showPopup('Test Room',test);}catch(error){window.dungeonBoardEditor.status(error.message);}};
  const wireHead=node('div','hud-window-head');wireHead.append(node('h3','','Connection'),button('×',()=>{wire.hidden=true;updateShade();},'hud-close'));wire.prepend(wireHead);document.body.append(wire);wire.classList.add('hud-wire-window');
  const wireSummary=node('div','hud-wire-summary'),wireEdit=node('div','hud-wire-edit');wireEdit.hidden=true;
  const summaryRows=node('div','handoff-facts');
  for(const id of ['w-title','w-badge','w-explanation','w-verification'])wireSummary.append($(id));
  wireSummary.append(summaryRows);
  const summaryButton=button('Handoff',()=>{wireSummary.hidden=false;wireEdit.hidden=true;});
  const editButton=button('Edit expectation',()=>{wireSummary.hidden=true;wireEdit.hidden=false;});
  const wireTabs=node('div','hud-tabs');wireTabs.append(summaryButton,editButton);
  for(const child of [...wire.children])if(child!==wireHead)wireEdit.append(child);
  wire.append(wireTabs,wireSummary,wireEdit);
  let wireHandoff={};
  function refreshWireSummary(){
    wireSummary.hidden=false;wireEdit.hidden=true;summaryRows.replaceChildren();
    const kinds={filled_form:'Filled form',document:'Document',test_receipt:'Test result / receipt',structured_data:'Structured data',text:'Text / report',other:'Other artifact',unspecified:'Not yet defined'};
    const states={filled:'Required fields filled',checks_passed:'Independent checks passed',complete:'Complete',validated:'Validated',reviewed:'Reviewed',present:'File present',unspecified:'Not yet defined'};
    for(const [caption,value] of [['Deliverable type',kinds[$('w-kind').value]],['File / artifact',$('w-artifact').value],['Format',wireHandoff.format||'Not specified'],['Required shape',wireHandoff.shape?(wireHandoff.shape.type+(wireHandoff.shape.required?' · fields: '+wireHandoff.shape.required.join(', '):'')):'Not specified by an executable check'],['Required state',states[$('w-state').value]],['Acceptance condition',$('w-criteria').value||'Not yet defined']]){
      const row=node('div','handoff-fact');row.append(node('small','',caption),node('p','',value));summaryRows.append(row);
    }
  }
  document.addEventListener('dungeon-wire-opened',event=>{wireHandoff=event.detail||{};refreshWireSummary();});
  new MutationObserver(()=>{if(!room.hidden){overlay.hidden=true;wire.hidden=true;menu.hidden=true;showTab(activeTab);}updateShade();}).observe(room,{attributes:true,attributeFilter:['hidden']});
  new MutationObserver(()=>{if(!wire.hidden){room.hidden=true;overlay.hidden=true;menu.hidden=true;refreshWireSummary();}updateShade();}).observe(wire,{attributes:true,attributeFilter:['hidden']});
  document.addEventListener('keydown',event=>{
    const editing=['INPUT','TEXTAREA','SELECT'].includes(document.activeElement?.tagName);
    if(event.key==='Escape'){closeAll();return;}
    if(editing||!overlay.hidden||!room.hidden||!wire.hidden)return;
    if(event.key.toLowerCase()==='f')$('board-zoom-fit').click();
    if(event.key.toLowerCase()==='m')window.switchDungeonView('triage');
  });
  document.addEventListener('dungeon-board-updated',event=>{const data=event.detail;title.textContent=String(data.label||'Dungeon Builder').replace(/^Skill · /,'');title.title=title.textContent;});
  window.dungeonHUD={showPopup,closeAll,showRoomTab:showTab};
  window.switchDungeonView('board');
})();
