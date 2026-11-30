'use strict';
(function(){
  const SVG_NS='http://www.w3.org/2000/svg';
  const GRID=40,NODE_W=240,NODE_H=104,MIN_X=-50000,MIN_Y=-50000,MAX_X=50000,MAX_Y=50000;
  const BASE_W=1480,BASE_H=720,MIN_ZOOM=0.03,MAX_ZOOM=2.5;
  const $=id=>document.getElementById(id);
  const svgEl=(tag,attrs,text)=>{
    const n=document.createElementNS(SVG_NS,tag);
    for(const [k,v] of Object.entries(attrs||{}))n.setAttribute(k,String(v));
    if(text!==undefined&&text!==null)n.textContent=String(text);
    return n;
  };
  const snap=(v,lo,hi)=>Math.max(lo,Math.min(hi,Math.round(v/GRID)*GRID));

  let mapData=null,selectedId=null,pendingWireFrom=null,pendingOutput=null,dragState=null,panState=null,didInitialFit=false,suppressRoomClick=false,skillItems=[],approvedTemplates=[];
  let viewMode=(()=>{try{return localStorage.getItem('dungeon-board-view')==='dungeon'?'dungeon':'graph';}catch{return 'graph';}})();
  let cam={x:0,y:0,w:BASE_W,h:BASE_H},cameraMode='overview',cameraRoomId=null,decisionPreview=null,persistedMap=null,boardLoad=0;

  async function api(path,data){
    const requestedMap=mapData;
    const r=await fetch(path,data?{method:'POST',headers:{'Content-Type':'application/json','X-Dungeon-Request':'1'},body:JSON.stringify(data)}:{});
    const j=await r.json();
    if(!r.ok)throw Error(j.error||'Request failed');
    if(j.dungeon_id&&Array.isArray(j.rooms)&&mapData===requestedMap)persistedMap=JSON.stringify(j);
    return j;
  }

  function roomCount(n){return n===1?'1 room':`${n} rooms`;}
  function setStatus(msg){for(const id of ['board-status','rd-status']){const s=$(id);if(s)s.textContent=msg;}}

  function clientToSvg(svg,clientX,clientY){
    const ctm=svg.getScreenCTM();
    if(!ctm)return {x:clientX,y:clientY};
    const pt=svg.createSVGPoint();
    pt.x=clientX;pt.y=clientY;
    const tr=pt.matrixTransform(ctm.inverse());
    return {x:tr.x,y:tr.y};
  }

  function applyCamera(){
    const svg=$('board-svg');
    if(svg)svg.setAttribute('viewBox',`${cam.x.toFixed(2)} ${cam.y.toFixed(2)} ${cam.w.toFixed(2)} ${cam.h.toFixed(2)}`);
    const bg=svg?.querySelector('.board-bg-rect');if(bg){bg.setAttribute('x',cam.x-100);bg.setAttribute('y',cam.y-100);bg.setAttribute('width',cam.w+200);bg.setAttribute('height',cam.h+200);}
    const pct=$('board-zoom-pct');
    const box=svg?.getBoundingClientRect();
    if(pct&&box)pct.textContent=`${Math.round(Math.min(box.width/cam.w,box.height/cam.h)*100)}%`;
    const rooms=mapData?.rooms||[],index=rooms.findIndex(room=>room.id===cameraRoomId),room=rooms[index];
    for(const card of svg?.querySelectorAll('.board-node')||[])card.classList.toggle('camera-focus',cameraMode==='room'&&card.dataset.roomId===cameraRoomId);
    document.dispatchEvent(new CustomEvent('dungeon-camera-changed',{detail:{mode:cameraMode,room_id:room?.id,label:room?.label||room?.id,index,count:rooms.length,is_gate:Boolean(room?.gate_station_id)||['scope-guard','security-shield'].includes(room?.station_id)}}));
  }

  function zoomAt(factor,pivot){
    const box=$('board-svg').getBoundingClientRect();
    const curZoom=Math.min(box.width/cam.w,box.height/cam.h);
    const nextZoom=Math.max(MIN_ZOOM,Math.min(MAX_ZOOM,curZoom*factor));
    const newW=box.width/nextZoom,newH=box.height/nextZoom;
    const px=pivot?pivot.x:(cam.x+cam.w/2);
    const py=pivot?pivot.y:(cam.y+cam.h/2);
    cam.x=px-(px-cam.x)*(newW/cam.w);
    cam.y=py-(py-cam.y)*(newH/cam.h);
    cam.w=newW;cam.h=newH;
    cameraMode='manual';applyCamera();
  }

  function freeCanvas(viewport,focused=false){
    const panel=document.querySelector('.request-desk:not(.collapsed)')?.getBoundingClientRect();
    const camera=document.querySelector('.hud-camera')?.getBoundingClientRect();
    const bottom=camera?Math.min(viewport.bottom,camera.top-(focused?76:20)):viewport.bottom;
    const canvas={left:viewport.left,top:viewport.top,right:viewport.right,bottom:Math.max(viewport.top+1,bottom)};
    if(!panel||panel.right<=canvas.left||panel.left>=canvas.right||panel.bottom<=canvas.top||panel.top>=canvas.bottom)return canvas;
    // Choose the largest unobstructed rectangle, including narrow/mobile views.
    const candidates=[
      {...canvas,left:Math.max(canvas.left,panel.right+20)},
      {...canvas,top:Math.max(canvas.top,panel.bottom+20)},
      {...canvas,right:Math.min(canvas.right,panel.left-20)},
      {...canvas,bottom:Math.min(canvas.bottom,panel.top-20)},
    ];
    const area=rect=>Math.max(0,rect.right-rect.left)*Math.max(0,rect.bottom-rect.top);
    return candidates.reduce((best,rect)=>area(rect)>area(best)?rect:best,{...canvas,right:canvas.left,bottom:canvas.top});
  }

  function focusRoom(roomId,collapse=true){
    const room=mapData?.rooms?.find(room=>room.id===(roomId||selectedId||cameraRoomId))||mapData?.rooms?.[0];
    if(!room)return false;
    const viewport=$('board-svg').getBoundingClientRect();let free=freeCanvas(viewport,true);
    const roomScale=()=>Math.min(1.25,Math.max(1,free.right-free.left)/(NODE_W+40),Math.max(1,free.bottom-free.top)/(NODE_H+48));
    const desk=document.querySelector('.request-desk');
    if(collapse&&roomScale()<0.85&&desk&&!desk.classList.contains('collapsed')){
      desk.classList.add('collapsed');desk.querySelector('[aria-label="Expand or collapse request"]').textContent='+';free=freeCanvas(viewport,true);
    }
    const scale=Math.max(MIN_ZOOM,roomScale());
    cam={x:room.ui.x+NODE_W/2-((free.left+free.right)/2-viewport.left)/scale,y:room.ui.y+window.DungeonWires.height(room)/2-((free.top+free.bottom)/2-viewport.top)/scale,w:viewport.width/scale,h:viewport.height/scale};
    cameraMode='room';cameraRoomId=room.id;applyCamera();return true;
  }

  function browseRoom(delta){
    const rooms=mapData?.rooms||[];if(!rooms.length)return;
    const index=rooms.findIndex(room=>room.id===(cameraRoomId||selectedId));
    focusRoom(rooms[Math.max(0,Math.min(rooms.length-1,Math.max(0,index)+delta))].id);
  }

  function fitBoard(readable=false){
    cameraMode='overview';
    if(!mapData||!mapData.rooms||!mapData.rooms.length){
      cam={x:0,y:0,w:BASE_W,h:BASE_H};
      applyCamera();
      return;
    }
    let minX=Infinity,minY=Infinity,maxX=-Infinity,maxY=-Infinity;
    for(const r of mapData.rooms){
      minX=Math.min(minX,r.ui.x);
      minY=Math.min(minY,r.ui.y);
      maxX=Math.max(maxX,r.ui.x+NODE_W);
      maxY=Math.max(maxY,r.ui.y+window.DungeonWires.height(r));
    }
    for(const route of window.DungeonWires.routes(mapData.rooms)){
      for(const point of route.points){minX=Math.min(minX,point.x);maxX=Math.max(maxX,point.x);minY=Math.min(minY,point.y);maxY=Math.max(maxY,point.y);}
      const label=window.DungeonWires.labelPoint(route);
      minX=Math.min(minX,label.x-74);maxX=Math.max(maxX,label.x+74);
      minY=Math.min(minY,label.y-12);maxY=Math.max(maxY,label.y+12);
    }
    const pad=80;
    const boxW=Math.max(NODE_W+pad*2,(maxX-minX)+pad*2);
    const boxH=Math.max(NODE_H+pad*2,(maxY-minY)+pad*2);
    const viewport=$('board-svg').getBoundingClientRect();
    const cx=(minX+maxX)/2,cy=(minY+maxY)/2;
    const free=freeCanvas(viewport),width=Math.max(1,free.right-free.left),height=Math.max(1,free.bottom-free.top);
    const scale=Math.max(MIN_ZOOM,Math.min(1,width/boxW,height/boxH));
    const newW=viewport.width/scale,newH=viewport.height/scale;
    cam={x:cx-((free.left+free.right)/2-viewport.left)/scale,y:cy-((free.top+free.bottom)/2-viewport.top)/scale,w:newW,h:newH};
    applyCamera();
    if(readable===true&&viewport.width<=720&&scale<0.85&&!document.querySelector('.request-restore-recovery:not([hidden])'))focusRoom();
  }

  function renderWires(svg){
    const routes=window.DungeonWires.routes(mapData.rooms);
    for(const route of routes){
      const d=window.DungeonWires.path(route,routes),point=window.DungeonWires.labelPoint(route);
      const wire=svgEl('path',{d,class:'board-wire','marker-end':'url(#board-arrow)'});
      const hit=svgEl('path',{d,class:'wire-hit'});
      const inspect=event=>{event.stopPropagation();if(window.openDungeonWire)window.openDungeonWire(route.from,route.to,route.dep);};
      const target=mapData.rooms.find(r=>r.id===route.to);
      const control=!route.dep.includes('.')&&(target.dependency_only||[]).includes(route.from);
      const entry=control&&(target.entry_binding_controls||[]).includes(route.from);
      hit.append(svgEl('title',{},control?'Completion prerequisite':'Data handoff — all connected recipients'));hit.addEventListener('click',inspect);
      const source=mapData.rooms.find(r=>r.id===route.from);
      const output=route.dep.includes('.')?route.dep.slice(route.from.length+1):source.outputs[0];
      const contract=source.output_contracts?.[output];
      const title=entry?'Level entry binding':control?'Prerequisite complete':contract?.name||'Handoff unspecified';
      const pill=svgEl('g',{class:'wire-purpose',role:'button',tabindex:0,'aria-label':`Expected handoff: ${title}`});
      pill.append(svgEl('rect',{x:point.x-74,y:point.y-12,width:148,height:24,rx:6,class:'wire-purpose-bg'}));
      pill.append(svgEl('text',{x:point.x,y:point.y+4,'text-anchor':'middle',class:'wire-purpose-text'},title.slice(0,25)));
      pill.addEventListener('click',inspect);pill.addEventListener('keydown',event=>{if(event.key==='Enter')inspect(event);});
      const start=route.points[0],end=route.points.at(-1);
      svg.append(wire,hit,pill,svgEl('circle',{cx:start.x,cy:start.y,r:routes.filter(r=>r.from===route.from).length>1?4:2,class:'connected-junction'}),svgEl('circle',{cx:end.x,cy:end.y,r:3,class:'connected-junction'}));
    }
  }

  function renderDecisionPreview(svg){
    svg.querySelector('#decision-preview')?.remove();
    if(!decisionPreview||decisionPreview.source!==selectedId)return;
    const source=mapData.rooms.find(r=>r.id===decisionPreview.source);if(!source)return;
    const group=svgEl('g',{id:'decision-preview'});
    const color=decisionPreview.outcome==='pass'?'#21e1cc':decisionPreview.outcome==='fail'?'#efb34f':'#69b6e8';
    const markerId='decision-arrow-'+decisionPreview.outcome;
    if(!svg.querySelector('#'+markerId)){const marker=svgEl('marker',{id:markerId,viewBox:'0 0 10 10',refX:8,refY:5,markerWidth:6,markerHeight:6,orient:'auto'});marker.append(svgEl('path',{d:'M 0 1 L 9 5 L 0 9 z',fill:color}));svg.querySelector('defs').append(marker);}
    for(const option of decisionPreview.options){
      const target=option.board_id===mapData.dungeon_id?mapData.rooms.find(r=>r.id===option.board_room_id):source.module_id===option.module_id&&source.module_room_id===option.room_id?source:mapData.rooms.find(r=>r.module_id===option.module_id&&r.module_room_id===option.room_id);
      if(!target)continue;
      const self=target.id===source.id,x=source.ui.x+NODE_W-16,y=source.ui.y+84;
      const d=self?`M ${x} ${y} C ${x+120} ${y-160} ${x-320} ${y-160} ${source.ui.x+18} ${y}`:`M ${x} ${y} Q ${(x+target.ui.x)/2} ${Math.min(y,target.ui.y)-90} ${target.ui.x+14} ${target.ui.y+84}`;
      const path=svgEl('path',{d,fill:'none',stroke:color,'stroke-width':3,'marker-end':`url(#${markerId})`,'stroke-dasharray':'8 5',class:'decision-path'});
      const label=svgEl('text',{x:source.ui.x+NODE_W/2,y:source.ui.y-28,'text-anchor':'middle',fill:color,class:'decision-wire-label'},self?`IF FAIL · RETRY ≤ ${option.max_visits}`:decisionPreview.outcome==='pass'?'IF PASS':decisionPreview.outcome==='fail'?'IF FAIL':'IF MISSING INFO');
      const open=async event=>{event.stopPropagation();await window.openDungeonRoom(source.id);if(window.dungeonHUD)window.dungeonHUD.showRoomTab('Routes');};
      path.addEventListener('click',open);label.addEventListener('click',open);group.append(path,label);
    }
    svg.insertBefore(group,svg.querySelector('.board-node'));
  }

  function renderNode(svg,room){
    const isGate=Boolean(room.gate_station_id)||['scope-guard','security-shield'].includes(room.station_id);
    const unbound=room.implementation_state==='UNBOUND';
    const needsSetup=!room.station_id&&(!(room.mission||room.instructions)||((room.mission||room.instructions)===room.exit_gate)||(['R4_tdd_red','R8_verify_green'].includes(room.id)&&!room.adapted));
    const tel=room.telemetry||{};
    const st=['pass','warn','fail'].includes(tel.status)?tel.status:'idle';
    const isSel=room.id===selectedId;
    const g=svgEl('g',{
      class:`board-node ${isGate?'board-gate':'board-work-room'} node-${st}${isSel?' selected':''}${unbound?' unbound-part':''}`,
      transform:`translate(${room.ui.x},${room.ui.y})`,
      'data-room-id':room.id,'data-purpose':room.purpose_category||'Unclassified','data-executor':room.station_id?'script':'model',
    });
    g.style.setProperty('--room-purpose',window.dungeonLibrarySearch.purposeColor(room.purpose_category));
    const dv=viewMode==='dungeon'&&window.dungeonSprites;
    const tx=dv&&!isGate?76:12;
    g.append(isGate?svgEl('polygon',{points:'0,52 120,0 240,52 120,104',class:'board-card-bg'+(dv?' dungeon-tile':'')}):svgEl('rect',{x:0,y:0,width:NODE_W,height:window.DungeonWires.height(room),rx:dv?2:8,class:'board-card-bg'+(dv?' dungeon-tile':'')}));

    if(dv){
      const kind=window.dungeonSprites.roomType(room);
      g.append(window.dungeonSprites.draw(window.dungeonSprites.spriteFor(room),window.dungeonSprites.tintFor(room),isGate?102:8,isGate?8:6,isGate?36:60));
      if(kind.loot&&!isGate){
        g.append(svgEl('rect',{x:46,y:44,width:26,height:26,rx:3,class:'room-loot-frame'}),window.dungeonSprites.drawLoot(kind.loot,47,45,24));
        if(kind.extra)g.append(svgEl('text',{x:70,y:42,'text-anchor':'end',class:'room-loot-extra'},'+'+kind.extra));
      }
      g.dataset.location=kind.location;if(kind.loot)g.dataset.loot=kind.loot;
    }else{
      g.append(svgEl('path',{d:isGate?'M 92 17 L 148 17':`M 10 2 L ${NODE_W-10} 2`,class:'room-purpose-stripe'}));
      if(isGate)g.append(svgEl('text',{x:120,y:29,'text-anchor':'middle',class:'gate-role-label'},'CHECK'));
    }
    const title=svgEl('text',{x:isGate?120:tx,y:isGate?(dv?56:46):22,'text-anchor':isGate?'middle':'start',class:'board-title'},String(room.label||room.id).slice(0,dv&&!isGate?16:20));
    title.append(svgEl('title',{},`${room.label||room.id} (${room.id})`));g.append(title);
    if(!isGate&&!dv)g.append(svgEl('rect',{x:164,y:8,width:66,height:18,rx:4,class:'board-pill'}));
    if(!dv||isGate)g.append(svgEl('text',{x:isGate?120:197,y:isGate?(dv?68:62):20,'text-anchor':'middle',class:'board-pill-text'},isGate?'PASS / HOLD':room.station_id?'STATION':needsSetup?'SETUP':({pass:'PASS',fail:'FAIL',warn:'REVIEW'})[st]||'DRAFT'));

    if(!isGate)g.append(svgEl('text',{x:tx,y:dv?40:44,class:'board-meta'},dv?window.dungeonSprites.roomType(room).location:unbound?'Blank part · bind implementation':needsSetup?'Needs configuration':({pass:'Checks passed',fail:'Checks failed',warn:'Needs review'})[st]||'Not tested'));
    const rawAndon=tel.andon?String(tel.andon):'';
    const shortAndon=rawAndon.length>21?(rawAndon.slice(0,20)+'…'):rawAndon;
    const andonText=rawAndon?`ANDON: ${shortAndon}`:room.purpose_category||'Unclassified';
    const lootText=dv&&!rawAndon&&window.dungeonSprites.roomType(room).loot?'yields '+window.dungeonSprites.roomType(room).lootLabel:andonText;
    const subEl=svgEl('text',{x:tx,y:dv?58:62,class:rawAndon?'board-andon':'board-meta'},lootText);
    if(rawAndon)subEl.append(svgEl('title',{},`ANDON: ${rawAndon}`));
    if(!isGate)g.append(subEl);
    const executorBadge=svgEl('text',{x:isGate?120:218,y:isGate?72:45,'text-anchor':'middle',class:'room-executor-badge'},unbound?'□':room.station_id?'S':'M');executorBadge.append(svgEl('title',{},unbound?'Unbound implementation':room.station_id?'Script driven':'Model driven'));g.append(executorBadge);

    const DW=window.DungeonWires,ins=DW.inputPins(room),outs=DW.outputPins(room),labels=!isGate;
    const short=path=>{const name=String(path).split('/').pop()||String(path);return name.length>15?name.slice(0,14)+'…':name;};
    const connectHere=e=>{
      e.stopPropagation();
      if(!pendingWireFrom||pendingWireFrom===room.id){selectRoom(room.id);return;}
      const src=mapData.rooms.find(r=>r.id===pendingWireFrom);
      if(!src)return;
      const out=pendingOutput&&(src.outputs||[]).includes(pendingOutput)?pendingOutput:((src.outputs&&src.outputs[0])||'artifact');
      const edge=`${src.id}.${out}`;
      room.depends_on=room.depends_on||[];
      const added=!room.depends_on.includes(edge);
      if(added)room.depends_on.push(edge);
      pendingWireFrom=null;pendingOutput=null;
      renderBoard();
      if(added)saveMap().catch(err=>{
        room.depends_on=room.depends_on.filter(d=>d!==edge);
        renderBoard();
        setStatus(err.message);
      });
    };
    const pin=(side,path,index,count)=>{
      const y=DW.pinYAt(room,index,count),left=side==='in',x=left?0:NODE_W;
      const active=left?(pendingWireFrom&&pendingWireFrom!==room.id):(pendingWireFrom===room.id&&(pendingOutput===path||(!pendingOutput&&index===0)));
      const p=svgEl('g',{class:`board-pin board-pin-${side}${active?' active':''}`,'data-pin':path||''});
      const hit=svgEl('rect',{x:left?-8:NODE_W-112,y:y-11,width:120,height:22,class:'board-pin-hit'});
      p.append(hit,svgEl('circle',{cx:x,cy:y,r:5,class:'board-pin-dot'}));
      const name=path?short(path):(left?'< IN':'OUT >');
      if(labels)p.append(svgEl('text',{x:left?10:NODE_W-10,y:y+4,'text-anchor':left?'start':'end',class:'board-pin-txt'+(path?'':' muted')},name));
      p.append(svgEl('title',{},path?`${left?'Input':'Output'}: ${path}`:(left?'Connect an output here':'Start a wire from this room')));
      p.addEventListener('click',left?connectHere:e=>{
        e.stopPropagation();
        const same=pendingWireFrom===room.id&&pendingOutput===path;
        pendingWireFrom=same?null:room.id;pendingOutput=same?null:path;
        renderBoard();
        setStatus(pendingWireFrom?`Select the room that should receive ${path?short(path):'this output'}.`:'Connection cancelled.');
      });
      g.append(p);
    };
    (ins.length?ins:[null]).forEach((path,i,all)=>pin('in',path,i,all.length));
    (outs.length?outs:[null]).forEach((path,i,all)=>pin('out',path,i,all.length));
    g.addEventListener('mousedown',e=>{
      if(e.sourceCapabilities?.firesTouchEvents)return;
      if(e.target.classList.contains('board-port')||e.target.classList.contains('board-port-txt'))return;
      e.stopPropagation();
      const pt=clientToSvg(svg,e.clientX,e.clientY);
      dragState={room,dx:pt.x-room.ui.x,dy:pt.y-room.ui.y,moved:false};
      selectedId=room.id;
      svg.querySelectorAll('.board-node').forEach(n=>n.classList.toggle('selected',n===g));
      renderInspector();
    });
    g.setAttribute('role','button');g.setAttribute('tabindex','0');g.setAttribute('aria-label',`Open ${isGate?'gate':'room'} ${room.label||room.id}`);
    const open=()=>{selectedId=room.id;renderInspector();if(window.openDungeonRoom)window.openDungeonRoom(room.id);};
    g.addEventListener('click',()=>{if(suppressRoomClick){suppressRoomClick=false;return;}open();});
    g.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();open();}});
    svg.append(g);
  }

  function renderInspector(){
    const empty=$('board-inspector-empty'),form=$('board-inspector-form');
    if(!mapData||!selectedId){if(empty)empty.hidden=false;if(form)form.hidden=true;return;}
    const room=mapData.rooms.find(r=>r.id===selectedId);
    if(!room){if(empty)empty.hidden=false;if(form)form.hidden=true;return;}
    empty.hidden=true;form.hidden=false;
    $('b-id').value=room.id;
    $('b-label').value=room.label||room.id;
    $('b-skill').value=room.skill||'';
    $('b-description').value=room.instructions||room.description||'';
    $('b-source-skill').value=room.source_skill||'';
    $('b-source-author').value=room.source_author||'';
    $('b-source-path').value=room.source_path||'';
    $('b-tier').value=room.model_tier||'system_1_local';
    $('b-sandbox').value=room.sandbox||'ro';
    $('b-output').value=(room.outputs&&room.outputs[0])||'';
    $('b-gate').value=room.exit_gate||'';

    const chips=$('b-deps-toggles');
    chips.replaceChildren();
    const activeSrc=new Set((room.depends_on||[]).map(d=>d.split('.',1)[0].trim()));
    for(const other of mapData.rooms){
      if(other.id===room.id)continue;
      const on=activeSrc.has(other.id);
      const btn=document.createElement('button');
      btn.type='button';
      btn.className=`dep-chip${on?' on':''}`;
      btn.textContent=(on?'- ':'+ ')+other.id;
      btn.onclick=()=>{
        const prev=[...(room.depends_on||[])];
        if(on){
          room.depends_on=prev.filter(d=>d.split('.',1)[0].trim()!==other.id);
        }else{
          const edge=`${other.id}.${(other.outputs&&other.outputs[0])||'artifact'}`;
          room.depends_on=[...prev,edge];
        }
        renderBoard();
        saveMap().catch(err=>{room.depends_on=prev;renderBoard();setStatus(err.message);});
      };
      chips.append(btn);
    }
    if(window.refreshNextLogicalRooms)window.refreshNextLogicalRooms(room.id);
  }

  function selectRoom(id){selectedId=id;renderBoard();}

  function renderBoard(){
    const svg=$('board-svg');
    if(!svg||!mapData)return;
    svg.replaceChildren();
    const defs=svgEl('defs',{});
    const pat=svgEl('pattern',{id:'board-grid',width:GRID,height:GRID,patternUnits:'userSpaceOnUse'});
    pat.append(svgEl('circle',{cx:2,cy:2,r:1.2,class:'board-grid-dot'}));
    const marker=svgEl('marker',{id:'board-arrow',viewBox:'0 0 10 10',refX:8,refY:5,markerWidth:6,markerHeight:6,orient:'auto'});
    marker.append(svgEl('path',{d:'M 0 1 L 9 5 L 0 9 z',class:'board-arrow-head'}));
    defs.append(pat,marker);
    const dungeon=viewMode==='dungeon'&&window.dungeonSprites;
    if(dungeon)defs.append(window.dungeonSprites.backgroundPattern(window.dungeonSprites.backgroundFor(mapData),'board-dungeon-bg'));
    svg.classList.toggle('dungeon-view',Boolean(dungeon));
    svg.append(defs);
    const bg=svgEl('rect',{x:-2000,y:-2000,width:6000,height:60000,fill:dungeon?'url(#board-dungeon-bg)':'url(#board-grid)',class:'board-bg-rect'});
    bg.addEventListener('mousedown',e=>{
      if(e.sourceCapabilities?.firesTouchEvents)return;
      if(e.button!==0)return;
      panState={startX:e.clientX,startY:e.clientY,camX:cam.x,camY:cam.y};
      svg.classList.add('panning');
    });
    svg.append(bg);
    renderWires(svg);
    for(const room of mapData.rooms)renderNode(svg,room);
    renderDecisionPreview(svg);
    renderInspector();
    applyCamera();
    const pre=$('board-json');
    if(pre)pre.textContent=JSON.stringify(mapData,null,2);
    document.dispatchEvent(new CustomEvent('dungeon-board-updated',{detail:mapData}));
  }

  async function saveMap(){
    const current=mapData,content=JSON.stringify(current);
    const saved=await api('/api/dungeon-map',current);
    if(mapData!==current||JSON.stringify(mapData)!==content)return;
    mapData=saved;
    renderBoard();
    setStatus(`Saved ${saved.label||'map'} · ${roomCount(saved.rooms.length)}.`);
  }


  async function refreshSavedBoards(){
    const sel=$('board-saved-select');
    if(!sel)return;
    const data=await api('/api/dungeon-map/boards');
    sel.replaceChildren();
    for(const b of (data.boards||[]).sort((a,b)=>window.dungeonLibrarySearch.compare(a.label,b.label))){
      const o=document.createElement('option');
      o.value=b.board_id;
      o.textContent=`${b.label} (${b.room_count}r · ${b.board_id})`;
      sel.append(o);
    }
    if(data.active_dungeon_id){
      const match=(data.boards||[]).find(b=>b.dungeon_id===data.active_dungeon_id);
      if(match)sel.value=match.board_id;
    }
    sel.dispatchEvent(new Event('boards-refreshed'));
  }

  function renderSkillOptions(){
    const sel=$('board-skill-select');
    if(!sel)return;
    const q=($('board-skill-search')?.value||'').trim().toLowerCase();
    const list=skillItems.filter(i=>window.dungeonLibrarySearch.matches(i.name+' '+i.description,q)).sort((a,b)=>window.dungeonLibrarySearch.compare(a.name,b.name));
    sel.replaceChildren();
    for(const item of list){
      const o=document.createElement('option');
      o.value=item.id;
      o.textContent=`${item.name} [${item.id.slice(0,8)}]`;
      sel.append(o);
    }
  }


  async function refreshBoardTemplates(){
    const sel=$('b-test-template');
    if(!sel)return;
    const data=await api('/api/conversions/templates');
    approvedTemplates=data.templates||[];
    sel.replaceChildren();
    if(!approvedTemplates.length){
      const o=document.createElement('option');o.value='';o.textContent='(No approved R9 templates yet)';sel.append(o);return;
    }
    for(const t of approvedTemplates){
      const o=document.createElement('option');
      o.value=t.rule_id;
      o.textContent=`${t.room_id} · ${t.check_kind} (${t.rule_summary.slice(0,36)})`;
      sel.append(o);
    }
  }
  window.refreshBoardTemplates=refreshBoardTemplates;

  async function ensureSkillCatalog(){
    if(skillItems.length)return;
    const triage=await api('/api/triage');
    skillItems=(triage.items||[]).filter(i=>i.kind==='skill');
    renderSkillOptions();
  }

  window.openSkillOnDungeonBoard=async function(itemId,attachGates){
    const module=await api('/api/module-library/convert-skill',{item_id:itemId});
    const board=await api('/api/dungeon-map/from-module',{module_id:module.module_id});
    mapData=board;selectedId=null;pendingWireFrom=null;pendingOutput=null;
    renderBoard();fitBoard(true);
    await refreshSavedBoards().catch(()=>{});
    setStatus(`Converted module ${board.source_skill_name||itemId} on DungeonBoard (${roomCount(board.rooms.length)}).`);
    if(window.switchDungeonView)window.switchDungeonView('board');
  };

  async function loadBoard(){
    const request=++boardLoad,current=mapData,content=JSON.stringify(current);
    const board=await api('/api/dungeon-map');
    if(request!==boardLoad||mapData!==current||JSON.stringify(mapData)!==content)return;
    mapData=board;
    if(selectedId&&!mapData.rooms.some(r=>r.id===selectedId))selectedId=null;
    renderBoard();
    if(!didInitialFit){didInitialFit=true;fitBoard(true);}
    await Promise.all([refreshSavedBoards(),ensureSkillCatalog(),refreshBoardTemplates()]).catch(()=>{});
    setStatus(`Map ready · ${roomCount(mapData.rooms.length)} · click a room to inspect it.`);
  }

  window.refreshDungeonBoard=loadBoard;
  window.dungeonBoardEditor={
    getView:()=>viewMode,
    setView(mode){viewMode=mode==='dungeon'?'dungeon':'graph';try{localStorage.setItem('dungeon-board-view',viewMode);}catch{}renderBoard();return viewMode;},
    focusRoom,browseRoom,selectRoom,
    getMap:()=>mapData,
    isPersisted:()=>JSON.stringify(mapData)===persistedMap,
    showDecisionPreview(options,outcome){decisionPreview={source:selectedId,options,outcome};renderDecisionPreview($('board-svg'));},
    selected:()=>mapData?.rooms.find(r=>r.id===selectedId),
    status:setStatus,
    async replace(board,roomId){if(board!==mapData)persistedMap=JSON.stringify(board);mapData=board;selectedId=roomId||board.rooms[0]?.id||null;renderBoard();fitBoard(true);setStatus(`Map ready · ${roomCount(board.rooms.length)} · click a room to inspect it.`);await refreshSavedBoards();},
    async saveRoom(roomId,changes){
      const current=mapData,content=JSON.stringify(current),copy=JSON.parse(content);
      const room=copy.rooms.find(r=>r.id===roomId);if(!room)throw Error('Room not found');
      const oldOutput=room.outputs[0];Object.assign(room,changes);
      for(const target of copy.rooms)target.depends_on=(target.depends_on||[]).map(dep=>dep===`${roomId}.${oldOutput}`?`${roomId}.${room.outputs[0]}`:dep);
      const saved=await api('/api/dungeon-map',copy);
      if(mapData!==current||JSON.stringify(mapData)!==content)throw Error('Saved room changes to the earlier dungeon. Your current dungeon remains open.');
      mapData=saved;renderBoard();setStatus('Room changes saved.');return mapData;
    },
    async loadModule(moduleId,roomId){
      const board=await api('/api/dungeon-map/from-module',{module_id:moduleId,room_id:roomId});
      await this.replace(board);if(window.switchDungeonView)window.switchDungeonView('board');
      setStatus(`Opened ${board.label}: ${roomCount(board.rooms.length)}.`);
    },
    async placeRoom(moduleId,roomId,afterRoomId){
      const board=await api('/api/dungeon-map/add-module-room',{module_id:moduleId,room_id:roomId,after_room_id:afterRoomId});
      const added=board.rooms.filter(r=>r.module_id===moduleId&&(!roomId||r.module_room_id===roomId)).at(-1);
      await this.replace(board,added.id);return added.id;
    },
    async visitDecision(option){
      if(option.board_id){
        if(option.board_id!==mapData.dungeon_id){mapData=await api('/api/dungeon-map/open',{board_id:option.board_id});}
        selectedId=option.board_room_id;renderBoard();return selectedId;
      }
      return this.visitRoom(option.module_id,option.room_id);
    },
    async visitRoom(moduleId,roomId){
      const active=mapData.rooms.find(r=>r.id===selectedId);
      const present=active?.module_id===moduleId&&active.module_room_id===roomId?active:mapData.rooms.find(r=>r.module_id===moduleId&&r.module_room_id===roomId);
      if(present){selectedId=present.id;renderBoard();return present.id;}
      return this.placeRoom(moduleId,roomId,selectedId);
    },
    async saveHandoff(fromId,toId,oldDep,contract){
      const current=mapData,content=JSON.stringify(current),copy=JSON.parse(content);
      const source=copy.rooms.find(r=>r.id===fromId);
      const oldPath=oldDep.includes('.')?oldDep.slice(fromId.length+1):source.outputs[0];
      const path=contract.path.trim();
      if(source.outputs.includes(oldPath))source.outputs=source.outputs.map(p=>p===oldPath?path:p);
      else if(!source.outputs.includes(path))throw Error('Choose a declared output, or add it in the room Contract tab.');
      source.output_contracts=source.output_contracts||{};const priorContract=source.output_contracts[oldPath]||{};delete source.output_contracts[oldPath];
      source.output_contracts[path]={...priorContract,kind:contract.kind,name:contract.name,required_state:contract.required_state,criteria:contract.criteria};
      source.checks=(source.checks||[]).map(c=>c.path===oldPath?{...c,path}:c);
      for(const room of copy.rooms){room.depends_on=(room.depends_on||[]).map(dep=>dep===`${fromId}.${oldPath}`?`${fromId}.${path}`:dep);room.inputs=(room.inputs||[]).map(p=>p===oldPath?path:p);if(!room.inputs.length)delete room.inputs;}
      const saved=await api('/api/dungeon-map',copy);
      if(mapData!==current||JSON.stringify(mapData)!==content)throw Error('Saved handoff changes to the earlier dungeon. Your current dungeon remains open.');
      mapData=saved;renderBoard();setStatus('Handoff saved. Source output and consumer connections updated.');return mapData;
    },
    async center(){const board=await api('/api/dungeon-map/center',{});await this.replace(board,selectedId);setStatus('Dungeon centered in the sandbox.');},
    async persist(){if(JSON.stringify(mapData)!==persistedMap)await saveMap();return mapData;},
  };

  const boardSvg=$('board-svg');
  if(boardSvg){
    let touchPan=null,touchRoom=null,suppressTouchClick=false;
    const endTouchPan=()=>{
      if(touchPan&&boardSvg.hasPointerCapture(touchPan.id))boardSvg.releasePointerCapture(touchPan.id);
      touchPan=null;boardSvg.classList.remove('panning');
    };
    boardSvg.addEventListener('pointerdown',event=>{
      if(event.pointerType!=='touch'){suppressTouchClick=false;return;}
      if(!event.isPrimary){endTouchPan();touchRoom=null;suppressTouchClick=true;return;}
      suppressTouchClick=false;
      if(event.target.closest('.board-node')){event.preventDefault();touchRoom={id:event.pointerId,x:event.clientX,y:event.clientY};return;}
      if(!event.target.classList.contains('board-bg-rect'))return;
      event.preventDefault();touchPan={id:event.pointerId,x:event.clientX,y:event.clientY,camX:cam.x,camY:cam.y};boardSvg.setPointerCapture(event.pointerId);
    });
    boardSvg.addEventListener('pointermove',event=>{
      if(touchRoom?.id===event.pointerId){if(Math.hypot(event.clientX-touchRoom.x,event.clientY-touchRoom.y)>=8)suppressTouchClick=true;event.preventDefault();return;}
      if(!touchPan||event.pointerId!==touchPan.id||Math.hypot(event.clientX-touchPan.x,event.clientY-touchPan.y)<8)return;
      event.preventDefault();const box=boardSvg.getBoundingClientRect();
      cam.x=touchPan.camX-(event.clientX-touchPan.x)*cam.w/box.width;cam.y=touchPan.camY-(event.clientY-touchPan.y)*cam.h/box.height;
      cameraMode='manual';boardSvg.classList.add('panning');applyCamera();
    });
    boardSvg.addEventListener('pointerup',event=>{if(touchPan?.id===event.pointerId)endTouchPan();if(touchRoom?.id===event.pointerId)touchRoom=null;});
    const cancelTouches=()=>{if(!touchPan&&!touchRoom)return;endTouchPan();touchRoom=null;suppressTouchClick=true;};
    boardSvg.addEventListener('pointercancel',cancelTouches);
    document.addEventListener('dungeon-popup-changed',cancelTouches);
    document.addEventListener('dungeon-board-updated',cancelTouches);
    boardSvg.addEventListener('click',event=>{if(suppressTouchClick){event.preventDefault();event.stopImmediatePropagation();suppressTouchClick=false;}},true);
    boardSvg.addEventListener('wheel',e=>{
      e.preventDefault();
      const pt=clientToSvg(boardSvg,e.clientX,e.clientY);
      zoomAt(e.deltaY<0?1.15:(1/1.15),pt);
    },{passive:false});
  }

  window.addEventListener('mousemove',e=>{
    const svg=$('board-svg');if(!svg)return;
    if(panState){
      const rect=svg.getBoundingClientRect();
      if(rect.width>0&&rect.height>0){
        const scale=Math.max(cam.w/rect.width,cam.h/rect.height);
        cam.x=panState.camX-(e.clientX-panState.startX)*scale;
        cam.y=panState.camY-(e.clientY-panState.startY)*scale;
        cameraMode='manual';applyCamera();
      }
      return;
    }
    if(!dragState)return;
    const pt=clientToSvg(svg,e.clientX,e.clientY);
    dragState.room.ui.x=snap(pt.x-dragState.dx,MIN_X,MAX_X);
    dragState.room.ui.y=snap(pt.y-dragState.dy,MIN_Y,MAX_Y);
    dragState.moved=true;
    renderBoard();
  });

  window.addEventListener('mouseup',()=>{
    const svg=$('board-svg');
    if(panState){
      panState=null;
      if(svg)svg.classList.remove('panning');
    }
    if(!dragState)return;
    const moved=dragState.moved;
    dragState=null;
    suppressRoomClick=moved;
    if(moved)saveMap().catch(err=>setStatus(err.message));
  });

  const bindField=(id,fn)=>{const n=$(id);if(n)n.onchange=()=>{const r=mapData?.rooms.find(x=>x.id===selectedId);if(!r)return;fn(r,n.value);renderBoard();};};
  bindField('b-label',(r,v)=>{r.label=v;});
  bindField('b-description',(r,v)=>{r.description=v;r.instructions=v;});
  bindField('b-source-skill',(r,v)=>{r.source_skill=v;});
  bindField('b-source-author',(r,v)=>{r.source_author=v;});
  bindField('b-skill',(r,v)=>{r.skill=v;});
  bindField('b-tier',(r,v)=>{r.model_tier=v;});
  bindField('b-sandbox',(r,v)=>{r.sandbox=v;});
  bindField('b-output',(r,v)=>{if(v.trim())r.outputs=[v.trim()];});
  bindField('b-gate',(r,v)=>{r.exit_gate=v;});

  const delBtn=$('b-delete-room');
  if(delBtn){
    delBtn.onclick=()=>{
      if(!mapData||!selectedId||mapData.rooms.length<=1)return;
      const doomed=selectedId;
      mapData.rooms=mapData.rooms.filter(r=>r.id!==doomed);
      for(const r of mapData.rooms)r.depends_on=(r.depends_on||[]).filter(d=>d.split('.',1)[0].trim()!==doomed);
      selectedId=null;
      renderBoard();
      saveMap().catch(err=>setStatus(err.message));
    };
  }

  for(const [btnId,profileId] of [
    ['board-preset-tdd','ecc_strict_tdd_v1'],
    ['board-preset-fast','rapid_prototype_v1'],
    ['board-preset-rescue','legacy_rescue_v1'],
    ['board-preset-drzero','dr_zero_calibration_v1'],
  ]){
    const btn=$(btnId);
    if(btn)btn.onclick=async()=>{
      try{
        mapData=await api('/api/dungeon-map/preset',{profile_id:profileId});
        selectedId=null;pendingWireFrom=null;pendingOutput=null;
        renderBoard();
        fitBoard(true);
        setStatus(`Switched preset to ${profileId}.`);
      }catch(err){setStatus(err.message);}
    };
  }

  if($('board-layout'))$('board-layout').onclick=async()=>{
    try{mapData=await api('/api/dungeon-map/layout',mapData||{});renderBoard();fitBoard();setStatus('Applied wave lane auto-layout.');}catch(err){setStatus(err.message);}
  };
  if($('board-zoom-in'))$('board-zoom-in').onclick=()=>zoomAt(1.2);
  if($('board-zoom-out'))$('board-zoom-out').onclick=()=>zoomAt(1/1.2);
  if($('board-zoom-fit'))$('board-zoom-fit').onclick=fitBoard;
  if($('board-zoom-reset'))$('board-zoom-reset').onclick=()=>{cam={x:0,y:0,w:BASE_W,h:BASE_H};cameraMode='manual';applyCamera();};
  window.addEventListener('resize',()=>{if(cameraMode==='room')focusRoom(cameraRoomId,false);else if(cameraMode==='overview')fitBoard();else applyCamera();});
  function addBlankRoom(){
    if(!mapData)return;
    const idx=mapData.rooms.length+1;
    let id=`R${idx}_gate`;
    while(mapData.rooms.some(r=>r.id===id))id+=`_x`;
    mapData.rooms.push({id,label:id,skill:'custom/gate',model_tier:'system_1_local',sandbox:'ro',depends_on:[],outputs:[`out/${id.toLowerCase()}.json`],exit_gate:'exit 0',ui:{x:snap(40+idx*40,GRID,MAX_X),y:40},telemetry:{status:'idle',pass_rate:1.0,last_turns:0,andon:null,conversion_count:0}});
    selectedId=id;renderBoard();
  }
  if($('board-add'))$('board-add').onclick=()=>{
    if(!mapData)return;
    if(window.openNewRoomPrompt)window.openNewRoomPrompt(mapData.rooms.find(r=>r.id===selectedId)||null,addBlankRoom);else addBlankRoom();
  };
  if($('board-skill-search'))$('board-skill-search').oninput=renderSkillOptions;
  if($('board-open-saved'))$('board-open-saved').onclick=async()=>{
    const bid=$('board-saved-select')?.value;if(!bid)return;
    try{mapData=await api('/api/dungeon-map/open',{board_id:bid});selectedId=null;pendingWireFrom=null;pendingOutput=null;renderBoard();fitBoard(true);setStatus(`Opened saved board ${mapData.dungeon_id}.`);}catch(err){setStatus(err.message);}
  };
  if($('board-open-skill'))$('board-open-skill').onclick=async()=>{
    const sid=$('board-skill-select')?.value;if(!sid)return;
    try{await window.openSkillOnDungeonBoard(sid,Boolean($('board-attach-gates')?.checked));}catch(err){setStatus(err.message);}
  };

  if($('b-apply-template'))$('b-apply-template').onclick=()=>{
    const rid=$('b-test-template')?.value;
    const t=approvedTemplates.find(x=>x.rule_id===rid);
    if(!t)return;
    if($('b-test-kind'))$('b-test-kind').value=t.check_kind||'non_empty';
    const exp=t.check_expected;
    const formatted=Array.isArray(exp)?exp.join(', '):(exp&&typeof exp==='object'?JSON.stringify(exp):String(exp??''));
    if($('b-test-expected'))$('b-test-expected').value=formatted;
    setStatus(`Applied approved template ${t.rule_id} (${t.check_kind}).`);
  };
  if($('b-test-room'))$('b-test-room').onclick=async()=>{
    if(!selectedId)return;
    const btn=$('b-test-room');
    const kind=$('b-test-kind')?.value||'non_empty';
    const rawExp=$('b-test-expected')?.value??'';
    let expected=rawExp;
    if(kind==='non_empty'){expected=parseInt(rawExp||'10',10)||10;}
    else if(['contains_all','not_contains','json_required_keys'].includes(kind)){
      expected=rawExp.split(',').map(s=>s.trim()).filter(Boolean);
    }
    else if(kind==='json_subset'){
      try{expected=JSON.parse(rawExp||'{}');}catch(err){setStatus('Expected value must be valid JSON object');return;}
    }
    btn.disabled=true;
    setStatus(`Admitting single-room test for ${selectedId} (${kind})…`);
    try{
      await saveMap();
      const res=await api('/api/dungeon-map/test-room',{
        room_id:selectedId,
        task_input:$('b-test-input')?.value||'',
        check_kind:kind,
        check_expected:expected,
      });
      setStatus(`Running ${res.job_id} for ${selectedId}…`);
      for(let i=0;i<90;i++){
        await new Promise(r=>setTimeout(r,1000));
        const jr=await api('/api/jobs/'+res.job_id);
        if(['CLEARED','ANDON','FAILED','CANCELLED'].includes(jr.status)){
          await loadBoard();
          setStatus(`Single-room test ${res.job_id} (${selectedId}): ${jr.status}`);
          break;
        }
      }
    }catch(err){setStatus(err.message);}finally{btn.disabled=false;}
  };

  if($('board-fork'))$('board-fork').onclick=async()=>{try{mapData=await api('/api/dungeon-map/fork',{board:mapData});selectedId=null;renderBoard();await refreshSavedBoards();setStatus(`Forked ${mapData.dungeon_id}; upstream version retained.`);}catch(err){setStatus(err.message);}};
  if($('board-save'))$('board-save').onclick=()=>saveMap().catch(err=>setStatus(err.message));
  if($('board-refresh'))$('board-refresh').onclick=()=>loadBoard().catch(err=>setStatus(err.message));
  if($('board-compile'))$('board-compile').onclick=async()=>{
    try{
      const res=await api('/api/dungeon-map/compile',mapData||{});
      if(res.draft){
        window.loadDungeonDraft(res.draft);
        window.switchDungeonView('designer');
      }
    }catch(err){setStatus(err.message);}
  };

  window.addBranchRoomFromWeb=async function(branch){
    if(!mapData||!branch||!branch.to_node)return;
    const srcId=selectedId;
    let nid=branch.to_node.replace(/[^A-Za-z0-9._-]+/g,'_');
    while(mapData.rooms.some(r=>r.id===nid))nid+='_b';
    const srcRoom=mapData.rooms.find(r=>r.id===srcId);
    const baseX=srcRoom?snap(srcRoom.ui.x+280,GRID,MAX_X):80;
    const baseY=srcRoom?snap(srcRoom.ui.y,GRID,MAX_Y):120;
    const deps=srcRoom?[srcRoom.id]:[];
    mapData.rooms.push({id:nid,label:branch.to_label||nid,skill:branch.to_node,stage:branch.to_stage||'BUILD',mastery_tier:branch.mastery_tier||'T0_SCOUT',model_tier:branch.to_kind==='station'?'system_1_local':'player_2',sandbox:'ro',depends_on:deps,outputs:[`out/${nid.toLowerCase()}.txt`],exit_gate:`Decision Web branch (${branch.to_stage})`,ui:{x:baseX,y:baseY},telemetry:{status:'idle',pass_rate:branch.p_pass||0.8,last_turns:0,andon:null,conversion_count:0}});
    selectedId=nid;renderBoard();fitBoard();await saveMap();
    setStatus(`Added Decision Web branch ${nid} from ${srcId||'START'}.`);
  };
  loadBoard().catch(()=>{});
})();
