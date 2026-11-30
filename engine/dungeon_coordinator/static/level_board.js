'use strict';
(function(){
  const roomCount=n=>n===1?'1 room':`${n} rooms`;
  const SVG_NS='http://www.w3.org/2000/svg';
  let lastRun=null;
  const node=(tag,cls,text)=>{
    const element=document.createElement(tag);
    if(cls)element.className=cls;
    if(text!==undefined)element.textContent=String(text);
    return element;
  };
  const svgNode=(tag,attributes,text)=>{
    const element=document.createElementNS(SVG_NS,tag);
    for(const [key,value] of Object.entries(attributes))element.setAttribute(key,String(value));
    if(text!==undefined)element.textContent=String(text);
    return element;
  };
  function runState(level,map){
    const request=lastRun?.request;
    if(!request||!request.board_revision_id||request.board_id!==map?.dungeon_id||request.board_revision_id!==map?.revision_id)return {label:'Untested',tone:'untested'};
    const mapped=Object.entries(request.board_level_map||{}).filter(([,value])=>value.level_id===level.id);
    const status=card=>lastRun.states[request.board_room_map?.[card]];
    const exits=mapped.filter(([,value])=>value.kind==='exit').map(([card])=>status(card));
    const rooms=mapped.filter(([,value])=>value.kind==='room').map(([card])=>status(card));
    const all=[...rooms,...exits];
    if(all.includes('failed'))return {label:'Failed',tone:'failed'};
    if(level.exit_ports?.length&&exits.length&&exits.every(value=>value==='passed'))return {label:'Exit checked',tone:'passed'};
    if(exits.some(value=>['running','checking','retry'].includes(value)))return {label:'Checking exit',tone:'checking'};
    if(rooms.includes('retry'))return {label:'Retrying room',tone:'running'};
    if(rooms.includes('running'))return {label:'Running',tone:'running'};
    if(rooms.includes('checking'))return {label:'Checking room',tone:'checking'};
    if(rooms.length&&rooms.every(value=>value==='passed'))return {label:'Awaiting exit',tone:'waiting'};
    if(rooms.includes('passed'))return {label:'Awaiting rooms',tone:'waiting'};
    return {label:'Untested',tone:'untested'};
  }
  function state(level,map){
    const entries=level.entry_ports||[],exits=level.exit_ports||[];
    const bound=entries.filter(port=>port.binding).length;
    const configured=exits.filter(port=>(port.checks||[]).some(check=>check.path===port.path&&check.kind)).length;
    const run=runState(level,map);
    return {entries,exits,bound,configured,run,
      summary:`${roomCount((level.room_ids||[]).length)} · entries ${bound}/${entries.length} · exit checks ${configured}/${exits.length} · ${run.label}`};
  }
  function outputDescription(port){
    const contract=port.output_contract||{},raw=String(contract.format||'').trim();
    const format=raw&&!['unspecified','unknown'].includes(raw.toLowerCase())?raw:'Unspecified';
    const basis={filename:' (from filename; confirm)',check:' (from check)',declared:' (declared)'}[contract.format_basis]||'';
    const interaction={static:'Static',interactive:'Interactive',editable:'Editable'}[contract.interaction];
    return `Format: ${format}${basis} · ${interaction?`Interaction: ${interaction}`:'Interaction unspecified'}`;
  }
  function outputSummary(port){
    const content=node('div','level-output-summary');
    content.append(node('p','level-output-properties',outputDescription(port)));
    const contract=port.output_contract||{};
    if(contract.interaction_details)content.append(node('p','level-note',`Interaction requirements: ${contract.interaction_details}`));
    if(contract.opens_with)content.append(node('p','level-note',`Opens with: ${contract.opens_with}`));
    if(contract.constraints)content.append(node('p','level-note',`Output requirements: ${contract.constraints}`));
    if(contract.required_libraries?.length)content.append(node('p','level-note',`Required libraries: ${contract.required_libraries.join(', ')}`));
    if(contract.language||contract.language_version)content.append(node('p','level-note',`Language: ${contract.language||'Unspecified'} · Version: ${contract.language_version||'Unspecified'}`));
    if(contract.style)content.append(node('p','level-note',`Style requirements: ${contract.style}`));
    return content;
  }
  function decorateLevelPopup(levelId){
    const level=window.dungeonBoardEditor?.getMap()?.levels?.find(item=>item.id===levelId);
    const content=document.querySelector('.dungeon-level-panel');
    if(!level||!content)return;
    content.dataset.levelId=levelId;
    const exits=content.querySelectorAll('article.level-port');
    for(const [index,port] of (level.exit_ports||[]).entries()){
      const target=exits[index];
      if(target&&!target.querySelector('.level-output-summary'))target.querySelector('h4')?.after(outputSummary(port));
    }
    updatePopupStates();
  }
  function updatePopupStates(){
    const map=window.dungeonBoardEditor?.getMap();
    for(const panel of document.querySelectorAll('.dungeon-level-panel[data-level-id],.level-list-card[data-level-id]')){
      const level=map?.levels?.find(item=>item.id===panel.dataset.levelId);
      if(!level){
        const summary=panel.querySelector('.level-summary,.level-live-summary');
        if(summary){summary.textContent='Level is not on the current map · Untested';summary.dataset.runState='untested';}
        for(const line of panel.querySelectorAll('.level-checks'))if(line.dataset.configuredLabel)line.textContent=line.dataset.configuredLabel;
        continue;
      }
      const status=state(level,map),summary=panel.querySelector('.level-summary,.level-live-summary');
      if(summary){summary.textContent=panel.classList.contains('level-list-card')?status.summary:`${roomCount(level.room_ids.length)} · ${status.run.label}`;summary.dataset.runState=status.run.tone;}
      for(const line of panel.querySelectorAll('.level-checks')){
        if(!line.dataset.configuredLabel)line.dataset.configuredLabel=line.textContent;
        line.textContent=status.run.tone==='passed'?'Acceptance checks passed at the level exit':line.dataset.configuredLabel;
      }
    }
  }
  const openLevel=window.openDungeonLevel;
  if(openLevel)window.openDungeonLevel=function(levelId){
    const result=openLevel.call(this,levelId);
    if(result?.then)return result.then(value=>{decorateLevelPopup(levelId);return value;});
    decorateLevelPopup(levelId);return result;
  };
  window.renderDungeonLevels=function(svg,map){
    if(!svg)return;
    svg.querySelectorAll('.dungeon-level-frames').forEach(element=>element.remove());
    if(!map?.levels?.length)return;
    const layer=svgNode('g',{class:'dungeon-level-frames'});
    for(const level of map.levels){
      const members=(map.rooms||[]).filter(room=>(level.room_ids||[]).includes(room.id)&&Number.isFinite(room.ui?.x)&&Number.isFinite(room.ui?.y));
      if(!members.length)continue;
      const x=Math.min(...members.map(room=>room.ui.x))-18;
      const y=Math.min(...members.map(room=>room.ui.y))-64;
      const width=Math.max(...members.map(room=>room.ui.x+240))-x+18;
      const height=Math.max(...members.map(room=>room.ui.y+104))-y+18;
      const status=state(level,map),label=level.label||'Unnamed level';
      const group=svgNode('g',{'data-level-id':level.id,'data-run-state':status.run.tone,class:'dungeon-level-frame'});
      group.append(svgNode('rect',{x,y,width,height,rx:12,class:'level-frame-boundary'}));
      const header=svgNode('g',{class:'level-frame-header',role:'button',tabindex:0,
        'aria-label':`Open level ${label}. ${status.summary}`});
      header.append(svgNode('rect',{x,y,width,height:46,rx:9,class:'level-frame-heading-bg'}));
      const limit=Math.max(16,Math.floor((width-26)/7));
      const title=label.length>limit?label.slice(0,limit-1)+'…':label;
      header.append(svgNode('text',{x:x+12,y:y+18,class:'level-frame-title'},title));
      const compact=`${roomCount(members.length)} · IN ${status.bound}/${status.entries.length} · CHECK ${status.configured}/${status.exits.length} · ${status.run.label}`;
      header.append(svgNode('text',{x:x+12,y:y+35,class:'level-frame-status'},compact));
      header.append(svgNode('title',{},`${label}\n${status.summary}\nConfigured checks are not verification. Open to configure boundaries.`));
      header.addEventListener('mousedown',event=>event.stopPropagation());
      header.addEventListener('pointerdown',event=>event.stopPropagation());
      header.addEventListener('click',event=>{event.stopPropagation();window.openDungeonLevel(level.id);});
      header.addEventListener('keydown',event=>{
        if(event.key==='Enter'||event.key===' '){event.preventDefault();event.stopPropagation();window.openDungeonLevel(level.id);}
      });
      group.append(header);layer.append(group);
    }
    const first=Array.from(svg.children).find(element=>!['defs','board-bg-rect'].includes(element.tagName)&&!element.classList.contains('board-bg-rect'));
    if(first)svg.insertBefore(layer,first);else svg.append(layer);
  };
  window.listDungeonLevels=function(){
    const board=window.dungeonBoardEditor?.getMap(),content=node('div','dungeon-level-panel dungeon-level-list');
    content.append(node('p','level-note','Levels are placed modules with explicit entry bindings and exported exits. Configured checks do not prove execution.'));
    for(const level of board?.levels||[]){
      const card=node('article','level-list-card'),status=state(level,board);
      card.dataset.levelId=level.id;
      const summary=node('p','level-note level-live-summary',status.summary);summary.dataset.runState=status.run.tone;
      card.append(node('h3','',level.label||'Unnamed level'),summary);
      if(status.bound<status.entries.length)card.append(node('p','level-missing',`${status.entries.length-status.bound} required entr${status.entries.length-status.bound===1?'y is':'ies are'} unbound.`));
      if(status.configured<status.exits.length)card.append(node('p','level-missing',`${status.exits.length-status.configured} exported exit${status.exits.length-status.configured===1?' needs':'s need'} acceptance checks.`));
      if(!status.exits.length)card.append(node('p','level-missing','No exported exits declared.'));
      for(const port of status.exits){
        const output=node('div','level-list-output');
        output.append(node('h4','',port.output_contract?.name||port.path),outputSummary(port));card.append(output);
      }
      const open=node('button','','Open level');open.type='button';open.setAttribute('aria-label',`Open level ${level.label||'Unnamed level'}`);
      open.onclick=()=>window.openDungeonLevel(level.id);card.append(open);content.append(card);
    }
    if(!board?.levels?.length)content.append(node('p','level-note','No levels on this map. Insert a multiroom module to create one.'));
    window.dungeonHUD.showPopup('Level · modules on this map',content);
  };
  document.addEventListener('dungeon-board-updated',event=>{window.renderDungeonLevels(document.getElementById('board-svg'),event.detail);updatePopupStates();});
  document.addEventListener('dungeon-run-updated',event=>{
    const detail=event.detail;
    lastRun=detail?.request?{request:detail.request,job:detail.job,states:{...detail.states}}:null;
    window.renderDungeonLevels(document.getElementById('board-svg'),window.dungeonBoardEditor?.getMap());
    updatePopupStates();
  });
  window.renderDungeonLevels(document.getElementById('board-svg'),window.dungeonBoardEditor?.getMap());
})();
