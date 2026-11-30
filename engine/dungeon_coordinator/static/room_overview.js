'use strict';
(function(){
  const $=id=>document.getElementById(id);
  const editor=()=>window.dungeonBoardEditor;
  const el=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined&&text!==null)n.textContent=String(text);return n;};
  const btn=(text,fn,cls)=>{const b=el('button',cls,text);b.type='button';b.onclick=fn;return b;};
  const file=p=>String(p).split('/').filter(Boolean).pop()||String(p);
  const list=items=>items.length<=1?(items[0]||''):items.slice(0,-1).join(', ')+' and '+items.at(-1);
  async function api(path,data){
    const r=await fetch(path,data?{method:'POST',headers:{'Content-Type':'application/json','X-Dungeon-Request':'1'},body:JSON.stringify(data)}:{});
    const j=await r.json();if(!r.ok)throw Error(j.error||'Request failed');return j;
  }
  let conversation=[],currentId=null;
  const isGate=room=>Boolean(room.gate_station_id)||['scope-guard','security-shield'].includes(room.station_id);

  function rooms(){return editor().getMap()?.rooms||[];}
  function labelOf(id){const r=rooms().find(x=>x.id===id);return r?.label||id;}
  function job(room){
    const text=String(room.purpose||room.mission||room.instructions||'').trim();
    if(!text)return '';
    const first=text.split(/(?<=[.!?])\s/)[0];
    return first.length>180?first.slice(0,177)+'…':first;
  }
  function doneWhen(room){
    const checks=room.checks||[];
    if(isGate(room))return 'its gate decides pass or hold on what it receives';
    if(checks.length)return `${checks.length} check${checks.length>1?'s':''} on its output${checks.length>1?'s':''} pass`;
    if(room.exit_gate&&room.exit_gate!=='exit 0')return 'its exit command passes';
    return '';
  }
  // One plain sentence: what comes in, what it does, what leaves, when it is done.
  function sentence(room){
    const ins=window.DungeonWires.inputPins(room).map(file),outs=(room.outputs||[]).map(file),what=job(room),done=doneWhen(room);
    const parts=[];
    parts.push(ins.length?`Takes in ${list(ins)}`:'Starts from nothing it receives');
    if(what)parts.push(what.charAt(0).toLowerCase()+what.slice(1).replace(/[.!?]$/,''));
    parts.push(outs.length?`and hands back ${list(outs)}`:'and hands back nothing yet');
    return parts.join(', ')+'.'+(done?` It's done when ${done}.`:" Nothing checks its work yet.");
  }
  function readiness(room){
    if(!room.station_id&&!job(room))return ['warn','Needs a job: tell Fox what this room should do.'];
    if(!(room.outputs||[]).length)return ['warn','Needs an output: what should leave this room?'];
    if(!isGate(room)&&!(room.checks||[]).length&&(!room.exit_gate||room.exit_gate==='exit 0'))return ['warn','Needs a way to check its work.'];
    return ['ok','Ready to test.'];
  }
  function comesIn(room){
    const box=el('ul','room-io');
    for(const path of window.DungeonWires.inputPins(room)){
      const from=(room.depends_on||[]).filter(d=>window.DungeonWires.depPath(d)===path).map(d=>labelOf(String(d).split('.',1)[0]));
      const contract=(room.input_contracts||{})[path]||{};
      const li=el('li');li.append(el('code','',file(path)),el('span','room-io-note',from.length?`from ${list(from)}`:'you provide it'));
      const ask=contract.question||(!from.length&&contract.description);
      if(!from.length)li.append(el('p','room-io-question',ask||'No question yet: ask Fox what this input should be.'));
      box.append(li);
    }
    if(!box.children.length)box.append(el('li','room-io-note','Nothing comes in.'));
    return box;
  }
  function leaves(room){
    const box=el('ul','room-io');
    for(const path of room.outputs||[]){
      const contract=(room.output_contracts||{})[path]||{};
      const to=rooms().filter(r=>(r.depends_on||[]).includes(`${room.id}.${path}`)).map(r=>r.label||r.id);
      const li=el('li');
      li.append(el('code','',file(path)));
      if(contract.name&&contract.name!==file(path))li.append(el('span','room-io-name',contract.name));
      li.append(el('span','room-io-note',to.length?`to ${list(to)}`:'end of the line'));
      box.append(li);
    }
    if(!box.children.length)box.append(el('li','room-io-note','Nothing leaves yet.'));
    return box;
  }

  function describeChange(key,before,after){
    const show=v=>Array.isArray(v)?v.map(file).join(', '):typeof v==='object'&&v?Object.keys(v).length+' item(s)':String(v??'—');
    const names={label:'Name',purpose:'Job',mission:'Instructions',inputs:'Comes in',outputs:'Leaves',input_contracts:'What to ask for each input',output_contracts:'Output descriptions',checks:'Checks'};
    return `${names[key]||key}: ${show(before)} → ${show(after)}`;
  }
  async function applyChanges(roomId,changes){
    const room=rooms().find(r=>r.id===roomId);if(!room)throw Error('The room is no longer on this board');
    const before={};for(const key of Object.keys(changes))before[key]=key in room?JSON.parse(JSON.stringify(room[key])):undefined;
    Object.assign(room,JSON.parse(JSON.stringify(changes)));
    try{await editor().persist();}catch(error){for(const [k,v] of Object.entries(before)){if(v===undefined)delete room[k];else room[k]=v;}throw error;}
    return before;
  }
  function proposalCard(roomId,result,log){
    const card=el('div','owl-proposal');
    card.append(el('p','owl-proposal-head','Fox suggests'));
    const room=rooms().find(r=>r.id===roomId)||{};
    const ul=el('ul');for(const [k,v] of Object.entries(result.changes))ul.append(el('li','',describeChange(k,room[k],v)));card.append(ul);
    if(result.skipped?.length)card.append(el('p','room-io-note','Left out: '+result.skipped.join('; ')));
    const row=el('div','owl-actions');let undo=null;
    const accept=btn('Accept',async()=>{
      accept.disabled=true;
      try{undo=await applyChanges(roomId,result.changes);row.replaceChildren(el('span','owl-done','Applied.'),btn('Undo',async()=>{
        try{await applyChanges(roomId,Object.fromEntries(Object.entries(undo).map(([k,v])=>[k,v===undefined?null:v])));log('owl','Undone.');refresh(roomId);}catch(e){log('owl',e.message);}
      }));refresh(roomId,false);}
      catch(e){accept.disabled=false;log('owl',e.message);}
    });
    row.append(accept,btn('Not this',()=>{card.remove();log('owl','Okay, left as it was. Tell me what to change instead.');}));
    card.append(row);return card;
  }
  function owlPanel(room){
    const box=el('section','owl-chat');
    const transcript=el('div','owl-transcript');transcript.setAttribute('aria-live','polite');
    const log=(who,text)=>{const p=el('p','owl-line owl-'+who);p.append(el('strong','',who==='person'?'You':'Fox'),document.createTextNode(' '+text));transcript.append(p);transcript.scrollTop=transcript.scrollHeight;};
    for(const t of conversation)log(t.role,t.text);
    const form=el('form','owl-form');const input=el('input');input.type='text';input.placeholder='Tell Fox what this room should do';input.maxLength=2000;input.setAttribute('aria-label','Message to Fox');
    const send=async text=>{
      text=String(text||'').trim();if(!text)return;
      log('person',text);conversation.push({role:'person',text});input.value='';input.disabled=true;
      try{
        const result=await api('/api/rooms/assist',{room_id:room.id,message:text,history:conversation.slice(0,-1)});
        log('owl',result.reply||'Done.');conversation.push({role:'owl',text:result.reply||''});
        if(Object.keys(result.changes||{}).length)transcript.append(proposalCard(room.id,result,log));
      }catch(error){log('owl',error.message);}
      finally{input.disabled=false;input.focus();}
    };
    form.onsubmit=e=>{e.preventDefault();send(input.value);};
    form.append(input,btn('Send',()=>send(input.value)));
    const chips=el('div','owl-chips');
    for(const prompt of ['Describe what this room should do','Write the question for each input I provide','Make it check its work','Add an input'])chips.append(btn(prompt,()=>send(prompt)));
    box.append(transcript,chips,form);
    if(!conversation.length)log('owl',`Tell me what ${room.label||'this room'} should do, or pick a prompt below. I'll suggest changes you can accept or undo.`);
    return box;
  }
  function overview(room){
    const root=$('rd-overview');if(!root)return;root.replaceChildren();
    const kind=window.dungeonSprites?.roomType(room);
    const head=el('div','room-overview-head');
    head.append(el('h3','',room.label||room.id));
    if(kind)head.append(el('p','room-io-note',`${kind.location}${kind.loot?' · yields '+kind.lootLabel:''}`));
    root.append(head,el('p','room-sentence',sentence(room)));
    const grid=el('div','room-io-grid');
    const inCol=el('div');inCol.append(el('h4','','Comes in'),comesIn(room));
    const outCol=el('div');outCol.append(el('h4','','Leaves'),leaves(room));
    grid.append(inCol,outCol);root.append(grid);
    const [tone,text]=readiness(room);root.append(el('p','room-ready room-ready-'+tone,text));
    const start=btn('Talk to Fox',()=>{start.replaceWith(owlPanel(room));},'owl-start');
    root.append(conversation.length?owlPanel(room):start);
  }
  async function underHood(room){
    const root=$('rd-under-hood');if(!root)return;root.replaceChildren();
    const runs=el('section');runs.append(el('h4','','What runs'));
    const script=room.station_id||room.gate_station_id;
    if(script){
      runs.append(el('p','',`Registered script: ${script}`));
      const pre=el('pre','room-code','Loading the script…');runs.append(pre);
      api('/api/stations/source/'+encodeURIComponent(script)).then(src=>{pre.textContent=src.source;runs.insertBefore(el('p','room-io-note',`${src.label} · version ${String(src.sha256).slice(0,12)} · read-only`),pre);}).catch(e=>{pre.textContent=e.message;});
    }else{
      const alias=room.model||room.model_route||'the default worker model';
      runs.append(el('p','',`A model (${alias}) follows these instructions:`),el('pre','room-code',room.mission||room.instructions||'No instructions yet.'));
    }
    const gate=el('section');gate.append(el('h4','','The gate'));
    const checks=room.checks||[];
    if(checks.length){
      const ul=el('ul','room-io');
      for(const c of checks){const li=el('li');li.append(el('code','',file(c.path)),el('span','room-io-note',`${c.kind} ${c.expected===undefined?'':JSON.stringify(c.expected).slice(0,120)}`));ul.append(li);}
      gate.append(ul);
    }else gate.append(el('p','room-io-note','No declarative checks.'));
    gate.append(el('p','room-io-note','Exit command'),el('pre','room-code',room.exit_gate||'exit 0'));
    root.append(runs,gate,btn('Edit in All settings',()=>window.dungeonHUD?.showRoomTab('Contract')));
  }
  function refresh(roomId,keepTab=true){
    const room=rooms().find(r=>r.id===roomId);if(!room)return;
    overview(room);underHood(room);
    if(!keepTab)window.dungeonHUD?.showRoomTab('Overview');
  }
  // "What should this room do?" Fox (or the description alone) makes the room, then it opens on Overview.
  window.openNewRoomPrompt=function(after,blank){
    const body=el('form','new-room');
    const box=el('textarea');box.rows=4;box.maxLength=2000;box.placeholder='Turn the brief into a one-page PDF flyer';box.setAttribute('aria-label','What should this room do?');
    body.append(el('h3','','What should this room do?'),box);
    let link=null;
    if(after){const label=el('label','new-room-after');link=el('input');link.type='checkbox';link.checked=true;label.append(link,document.createTextNode(` Connect after ${after.label||after.id}`));body.append(label);}
    const note=el('p','room-io-note','Fox drafts the files, input questions and checks; you can change anything afterwards.');
    const row=el('div','owl-actions');
    const create=btn('Create room',async()=>{
      const description=box.value.trim();if(!description){note.textContent='Say what the room should do first.';box.focus();return;}
      create.disabled=true;note.textContent='Fox is drafting the room…';
      try{
        const result=await api('/api/rooms/new',{description,after_room_id:link?.checked?after.id:null});
        conversation=[{role:'person',text:description},{role:'owl',text:result.owl.reply||'Here is your room.'}];currentId=result.room_id;
        window.dungeonHUD?.closeAll?.();
        await editor().replace(result.board,result.room_id);
        await window.openDungeonRoom(result.room_id);
      }catch(error){note.textContent=error.message;create.disabled=false;}
    });
    row.append(create,btn('Blank room',()=>{window.dungeonHUD?.closeAll?.();blank();}));
    body.append(row,note);
    body.onsubmit=e=>{e.preventDefault();create.click();};
    window.dungeonHUD.showPopup('New room',body);box.focus();
  };
  window.dungeonRoomOverview={
    render(detail){
      const room=rooms().find(r=>r.id===detail.room.id)||detail.room;
      if(currentId!==room.id){conversation=[];currentId=room.id;}
      overview(room);underHood(room);window.dungeonHUD?.showRoomTab('Overview');
    },
    sentence,readiness,
  };
})();
