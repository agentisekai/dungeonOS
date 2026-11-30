'use strict';
(function(){
  const form=document.getElementById('chat-form'),input=document.getElementById('message'),log=document.getElementById('conversation');
  if(!form||!input||!log)return;
  const sheet=document.createElement('link');sheet.rel='stylesheet';sheet.href='/chat_ui.css';document.head.append(sheet);
  const chatSection=form.closest('section');chatSection.id='owl-chat';chatSection.querySelector('h2').remove();
  const remaining=chatSection.parentElement.querySelector('section:last-child');if(remaining!==chatSection)remaining.classList.add('run-tools');
  const dock=document.createElement('aside');dock.id='owl-dock';dock.setAttribute('aria-label','Fox chat');dock.append(chatSection);
  document.body.append(dock);document.body.classList.add('owl-docked');
  const narrow=window.matchMedia('(max-width: 899px)');
  const desk=document.querySelector('.request-desk'),deskPrompt=document.getElementById('request-prompt'),deskAction=document.getElementById('request-action');
  if(desk){desk.classList.add('owl-run-desk');dock.append(desk);}
  const deskFiles=document.getElementById('request-attachments'),deskList=desk?.querySelector('.request-files'),deskStatus=document.getElementById('request-status');
  const attachButton=document.createElement('button');attachButton.type='button';attachButton.className='owl-attach';attachButton.textContent='📎';
  attachButton.title='Attach files for Fox to run with';attachButton.setAttribute('aria-label','Attach files');
  attachButton.onclick=()=>deskFiles?.click();
  form.insertBefore(attachButton,form.querySelector('button[type=submit]'));
  if(deskList){deskList.classList.add('owl-files');form.after(deskList);}
  if(deskStatus){deskStatus.classList.add('owl-run-status');(deskList||form).after(deskStatus);}
  const mapTitle=document.getElementById('hud-map-title');
  const airBadge=document.createElement('button');airBadge.type='button';airBadge.className='air-badge';
  if(mapTitle){const header=document.createElement('div');header.className='map-header';header.append(mapTitle,airBadge);document.body.append(header);}
  function paintAir(on){airBadge.textContent=on?'🔒 Privacy mode':'🌐 Outside AI allowed';airBadge.classList.toggle('on',on);
    airBadge.title=on?'Privacy mode: this project\u2019s data stays on your machines. Click to allow outside AI.':'Outside AI may be used for this project. Click to turn on privacy mode.';}
  async function setAirGap(on){
    await window.dungeonBoardEditor?.persist?.();
    const map=window.dungeonBoardEditor?.getMap?.();if(!map)throw Error('The map is still loading.');
    const saved=await api('/api/dungeon-map',{...map,private:on});await window.dungeonBoardEditor.replace(saved);
    paintAir(saved.private===true||(saved.private===undefined&&saved.air_gapped===true));await window.dungeonRequestDesk?.refreshPrivacy?.();return saved;
  }
  airBadge.onclick=()=>setAirGap(!airBadge.classList.contains('on')).catch(error=>{status.textContent=error.message;});
  setTimeout(()=>window.dungeonRequestDesk?.refreshPrivacy?.().then(value=>paintAir(value?.private===true)),0);
  let lastTask='';
  function deskButton(kind){return kind==='test'?[...desk.querySelectorAll('.request-controls button')].find(b=>b.textContent.trim()==='Test'):desk.querySelector('.request-use');}
  async function runOnDesk(kind,boardId,taskText){
    if(!desk||!deskPrompt)throw Error('The run panel is not available.');
    const current=window.dungeonBoardEditor?.getMap?.();
    if(boardId&&current?.dungeon_id!==boardId){
      const board=await api('/api/dungeon-map/open',{board_id:boardId});await window.dungeonBoardEditor.replace(board);
    }
    deskPrompt.value=taskText||lastTask||deskPrompt.value;deskPrompt.dispatchEvent(new Event('input',{bubbles:true}));
    if(kind==='use'&&deskAction){deskAction.value='use';deskAction.dispatchEvent(new Event('change',{bubbles:true}));}
    deskButton(kind)?.click();
  }
  function offerCard(offer,taskText){
    const card=node('div');card.className='owl-offer';
    const test=node('button','Test it'),run=node('button','Crawl'),skip=node('button','Not now');
    for(const b of [test,run,skip])b.type='button';run.className='owl-offer-run';
    const done=text=>{card.replaceChildren(node('span',text));};
    test.onclick=()=>runOnDesk('test',offer.board_id,taskText).then(()=>done('Testing on '+offer.label+' · progress below')).catch(error=>done(error.message));
    run.onclick=()=>runOnDesk('use',offer.board_id,taskText).then(()=>done('Crawling '+offer.label+' · progress below')).catch(error=>done(error.message));
    skip.onclick=()=>done('Not run.');
    card.append(test,run,skip);
    for(const other of offer.others||[]){
      const pick=node('button','Use '+other.label+' instead');pick.type='button';
      pick.onclick=()=>{lastOffer=other;card.replaceWith(offerCard({...other,others:[]},taskText));};card.append(pick);
    }
    return card;
  }
  let lastOffer=null;
  window.openDungeonChat=()=>{document.body.classList.remove('owl-map-open');input.focus();};
  const node=(tag,text)=>{const value=document.createElement(tag);if(text!==undefined)value.textContent=text;return value;};
  chatSection.querySelector(':scope > p.muted').textContent='Enter sends · Shift+Enter for a new line · every turn is saved to memory.';
  log.replaceChildren(node('p','Ask a question or describe your task.'));
  const toolbar=node('div'),status=node('p','Checking conversation saving…'),fresh=node('button','New conversation'),history=node('button','Conversations'),modeSwitch=node('button'),close=node('button','Map');
  toolbar.className='row';fresh.type=history.type=modeSwitch.type=close.type='button';modeSwitch.className='owl-mode';close.className='owl-close';
  status.setAttribute('role','status');status.className='muted';toolbar.append(modeSwitch,history,fresh,close);
  close.onclick=()=>{document.body.classList.add('owl-map-open');requestAnimationFrame(()=>{window.dispatchEvent(new Event('resize'));document.getElementById('board-zoom-fit')?.click();});};
  let mode=localStorage.getItem('dungeon-chat-mode')==='chat'?'chat':'dungeon';
  function applyMode(){
    const chat=mode==='chat';document.body.classList.toggle('owl-just-chat',chat);
    modeSwitch.textContent=chat?'Show dungeon runs':'Just chat';modeSwitch.setAttribute('aria-pressed',String(chat));
    input.placeholder=chat?'Just chat with Fox. Nothing runs from here.':'Ask a question or describe your task…';
  }
  modeSwitch.onclick=()=>{mode=mode==='chat'?'dungeon':'chat';localStorage.setItem('dungeon-chat-mode',mode);applyMode();input.focus();
    if(mode==='dungeon')requestAnimationFrame(()=>{window.dispatchEvent(new Event('resize'));document.getElementById('board-zoom-fit')?.click();});};
  applyMode();
  // Enter sends; Shift+Enter adds a new line.
  input.addEventListener('keydown',event=>{if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();form.requestSubmit();}});
  log.before(toolbar,status);form.querySelector('button[type=submit]').textContent='Send';
  let pendingOffer=null;
  let conversationId=localStorage.getItem('dungeon-active-conversation'),busy=false,posting=false,restoring=true,version=0,pending=null,timer=null,snapshot=null;
  async function api(path,data){
    const response=await fetch(path,data?{method:'POST',headers:{'Content-Type':'application/json','X-Dungeon-Request':'1'},body:JSON.stringify(data)}:{});
    const value=await response.json();if(!response.ok)throw Error(value.error||'Conversation unavailable');return value;
  }
  function controls(){
    const submit=form.querySelector('button[type=submit]');submit.disabled=busy||restoring;
    submit.textContent=pending?.saving?'Retry saving':'Send';fresh.disabled=history.disabled=busy||restoring;
  }
  // Fox writes light Markdown: show **bold** as bold, everything else as plain text (never as HTML).
  function richText(text){
    const out=document.createDocumentFragment();
    for(const part of String(text).split(/(\*\*[^*\n]+\*\*|\[[^\]\n]+\]\(https?:\/\/[^\s)]+\))/)){
      const link=/^\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)$/.exec(part);
      if(link){const a=document.createElement('a');a.href=link[2];a.textContent=link[1];a.target='_blank';a.rel='noopener noreferrer';out.append(a);}
      else if(/^\*\*[^*\n]+\*\*$/.test(part))out.append(node('strong',part.slice(2,-2)));
      else if(part)out.append(document.createTextNode(part.replace(/^-{3,}$/gm,'')));
    }
    return out;
  }
  const runnerNames={image:'Picture (local)',research:'Research (Codex + web)',task:'Runner'};
  const engineNames={localgpu:'Picture (local)',codex:'Picture (Codex)'};
  const runnerName=item=>item.kind==='image'&&item.engine?engineNames[item.engine]||runnerNames.image:runnerNames[item.kind]||'Runner';
  // Picture questions (owner, 2026-11-27): a few boxes instead of a back-and-forth; Make it sends the result to Fox.
  function pictureCard(brief){
    const card=node('form');card.className='owl-picture';
    const field=(label,control)=>{const box=node('label');box.append(node('span',label),control);card.append(box);return control;};
    const text=(value,placeholder)=>{const box=document.createElement('input');box.type='text';box.value=value||'';box.placeholder=placeholder;return box;};
    const chips=(label,options,chosen)=>{
      const group=node('div');group.className='owl-chips';group.setAttribute('role','radiogroup');group.setAttribute('aria-label',label);
      for(const option of options){
        const value=typeof option==='string'?option:option.id,name=typeof option==='string'?option:option.label;
        const chip=node('button',name);chip.type='button';chip.dataset.value=value;chip.setAttribute('role','radio');
        if(option.available===false){chip.disabled=true;chip.title=option.note||'';}else if(option.note)chip.title=option.note;
        chip.setAttribute('aria-checked',String(value===chosen));
        chip.onclick=()=>{const on=chip.getAttribute('aria-checked')!=='true';for(const other of group.children)other.setAttribute('aria-checked','false');chip.setAttribute('aria-checked',String(on||group.dataset.required==='1'));};
        group.append(chip);
      }
      const box=node('div');box.className='owl-chip-row';box.append(node('span',label),group);card.append(box);return group;
    };
    const picked=group=>group.querySelector('[aria-checked=true]')?.dataset.value||'';
    const subject=field('What should it show?',text(brief.subject,'e.g. a very drunk owl'));
    const style=chips('Style',['Photo','Illustration','Watercolor','Painting','3D render','Sketch','Cartoon'],brief.style);
    const realism=chips('Realism',['Photo-real','Realistic','Stylized','Loose / abstract'],brief.realism);
    const where=field('Where is it?',text('','e.g. on a bar stool at closing time'));
    const extras=field('Holding or wearing anything? Other details?',text('','e.g. holding a bottle of whiskey'));
    const shape=chips('Shape',[{id:'square',label:'Square'},{id:'wide',label:'Wide'},{id:'tall',label:'Tall'}],brief.shape||'square');shape.dataset.required='1';
    const engine=chips('Made by',brief.engines||[{id:'localgpu',label:'Local'}],'localgpu');engine.dataset.required='1';
    const notes=(brief.engines||[]).filter(e=>e.available===false&&e.note).map(e=>e.label+': '+e.note.toLowerCase());
    if(notes.length){const hint=node('p',notes.join(' · '));hint.className='muted';card.append(hint);}
    const make=node('button','Make it');make.type='submit';make.className='owl-offer-run';card.append(make);
    card.onsubmit=event=>{
      event.preventDefault();
      const what=subject.value.trim();if(!what){subject.focus();return;}
      const parts=[what,where.value.trim(),extras.value.trim()].filter(Boolean).join(', ');
      const look=[picked(style)&&picked(style)+' style',picked(realism)&&picked(realism).toLowerCase()].filter(Boolean).join(', ');
      const description=parts+(look?'. '+look:'');
      card.replaceChildren(node('span','Sent: '+description));
      input.value='Make the picture: '+description+' (engine: '+(picked(engine)||'localgpu')+', shape: '+(picked(shape)||'square')+')';
      form.requestSubmit();
    };
    setTimeout(()=>subject.focus(),0);
    return card;
  }
  function fileView(runId,file){
    const url='/api/owl-runs/'+runId+'/files/'+encodeURIComponent(file.name);
    if(String(file.type||'').startsWith('image/')){
      const link=document.createElement('a');link.href=url;link.target='_blank';link.rel='noopener';
      const img=document.createElement('img');img.src=url;img.alt=file.name;img.loading='lazy';img.className='owl-img';link.append(img);return link;
    }
    const link=document.createElement('a');link.href=url;link.download=file.name;link.textContent='📄 '+file.name;link.className='owl-file';return link;
  }
  // A line Fox posted itself (a module started or finished, a question, a made dungeon) is not a runner's result.
  // Until 2026-11-29 every such line was headed "Runner · could not finish", cleared runs included.
  const foxStopped=['HELD','FAILED','ANDON','STOPPED','max_steps_exceeded','decision_failed','held','exit_failed','no_plan','cannot'];
  const foxAsks=['NEEDS_INPUT','NEEDS_ANSWER'];
  const foxLine=message=>!message.run_id&&!runnerNames[message.kind];
  // the level and the run a line is about, so earlier levels can be opened from the conversation
  function levelLinks(message){
    const row=node('div');row.className='owl-runner-files';
    if(message.module_id){
      const open=node('button','Open level '+message.module_id);open.type='button';
      open.onclick=async()=>{try{const board=await api('/api/dungeon-map/open',{board_id:message.module_id});await window.dungeonBoardEditor.replace(board);}catch(error){status.textContent=error.message;}};
      row.append(open);
    }
    if(message.job_id){
      const show=node('button','Show run '+message.job_id);show.type='button';
      show.onclick=()=>{try{inspectJob(message.job_id);}catch(error){status.textContent=error.message;}};
      row.append(show);
    }
    if(message.pathfinder_run_id)row.append(node('span','Pathfinder run '+message.pathfinder_run_id));
    return row.children.length?row:null;
  }
  function runnerResult(message){
    const fox=foxLine(message),failed=fox?foxStopped.includes(message.state):message.state!=='DONE';
    const box=node('div');box.className='owl-runner '+(failed?'failed':'done');
    box.append(node('strong',fox?'Fox'+(failed?' · stopped':foxAsks.includes(message.state)?' · asks':''):runnerName(message)+(message.state==='DONE'?'':' · could not finish')));
    const body=node('div');body.className='owl-runner-body';body.append(richText(message.content||''));box.append(body);
    if(fox){const links=levelLinks(message);if(links)box.append(links);}
    if(message.files?.length){const files=node('div');files.className='owl-runner-files';for(const f of message.files)files.append(fileView(message.run_id,f));box.append(files);}
    if(message.sent?.text){const sent=document.createElement('details');sent.append(node('summary','What was sent'+(message.sent.filter==='presidio'?' · Presidio hid '+(message.sent.hidden_details||0)+' personal detail'+(message.sent.hidden_details===1?'':'s'):'')),node('pre',message.sent.text));box.append(sent);}
    return box;
  }
  async function startRunner(runner){
    const card=node('div');card.className='owl-runner working';card.append(node('strong',runnerName(runner)+' · working…'));
    log.append(card);log.scrollTop=log.scrollHeight;
    try{
      const run=await api('/api/owl-runs',{kind:runner.kind,prompt:runner.prompt,conversation_id:conversationId,...(runner.engine?{engine:runner.engine,shape:runner.shape}:{})});
      const started=Date.now();
      while(true){
        await new Promise(resolve=>setTimeout(resolve,3000));
        const value=await api('/api/owl-runs/'+run.run_id);
        if(value.state!=='RUNNING'){
          card.replaceWith(runnerResult({...value,engine:value.options?.engine,content:value.state==='DONE'?(value.answer||'Done.'):'The runner could not finish: '+(value.error||'unknown error')}));
          log.scrollTop=log.scrollHeight;return;
        }
        card.querySelector('strong').textContent=runnerName(runner)+' · working… '+Math.round((Date.now()-started)/1000)+'s';
      }
    }catch(error){card.replaceChildren(node('strong','Runner could not start: '+error.message));}
  }
  // Fox posts later lines into the conversation (a run started, a question, the finished piece). Until 2026-11-29
  // the page stopped looking after Fox's first reply, so they only showed after another message or a reload.
  setInterval(async()=>{
    if(busy||restoring||posting||!conversationId||document.hidden)return;
    const id=conversationId,seen=snapshot?.events?.at(-1)?.receipt.sequence||0;
    try{
      const record=await api('/api/conversations/'+id);
      if(id===conversationId&&!busy&&!restoring&&!posting&&(record.events?.at(-1)?.receipt.sequence||0)>seen)render(record);
    }catch(error){}
  },3000);
  function render(record){
    snapshot=record;log.replaceChildren();
    for(const message of record.messages||[]){
      if(message.type==='runner_result'){log.append(runnerResult(message));continue;}
      const row=node('p'),who=node('strong',message.role==='user'?'You: ':'Fox: ');row.append(who,richText(message.content));log.append(row);
    }
    if(!(record.messages||[]).length)log.append(node('p','Start with your task or ask what is running.'));
    log.scrollTop=log.scrollHeight;
  }
  async function restore(id,requestVersion){
    const record=await api('/api/conversations/'+id);
    if(requestVersion!==version||id!==conversationId)return;
    if(snapshot?.conversation_id===id&&(record.events?.at(-1)?.receipt.sequence||0)<(snapshot.events?.at(-1)?.receipt.sequence||0))return;
    render(record);busy=posting||record.state==='RUNNING';
    if(busy){
      const submitted=(record.messages||[]).some(message=>message.role==='user'&&message.turn_id===pending?.turn_id);
      status.textContent=record.state==='RUNNING'||submitted?'Your message is saved · Fox is working…':'Saving your message…';
      if(submitted&&input.value===pending.message&&!pending.saving)input.value='';
      timer=setTimeout(()=>restore(id,requestVersion).catch(error=>{if(requestVersion===version)showError(error);}),1000);
    }
    else if(record.state==='UNSAVED_REPLY'){
      pending={turn_id:record.pending_turn_id,message:record.pending_message,saving:true};
      status.textContent='The reply has not been saved. Retry saving this turn.';
    }else if(['INTERRUPTED','FAILED'].includes(record.state)){
      pending=null;status.textContent=record.error||'Your message is saved, but this turn has no saved reply. It was not run again. You can send a new message.';
    }else{pending=null;status.textContent='Saved to memory';}
    restoring=false;controls();
  }
  function showError(error){busy=posting;restoring=false;status.textContent=error.message+' Your input and previous archive remain available.';controls();}
  input.addEventListener('input',()=>{if(pending&&!pending.saving&&pending.message!==input.value)pending=null;});
  fresh.onclick=async()=>{
    if(busy||restoring)return;const oldId=conversationId;restoring=true;controls();
    try{
      const record=await api('/api/conversations/start',{});version++;clearTimeout(timer);conversationId=record.conversation_id;
      localStorage.setItem('dungeon-active-conversation',conversationId);pending=null;render(record);status.textContent='New conversation saved · earlier conversations remain in Chronicler';
    }catch(error){conversationId=oldId;showError(error);}
    finally{restoring=false;controls();}
  };
  history.onclick=async()=>{
    if(busy||restoring)return;restoring=true;controls();
    try{
      const result=await api('/api/conversations'),body=node('section');
      if(!result.conversations?.length)body.append(node('p','No saved conversations in this workspace yet.'));
      for(const entry of result.conversations||[]){
        const choose=node('button',new Date(entry.timestamp).toLocaleString());choose.type='button';
        choose.dataset.conversationId=entry.conversation_id;
        choose.onclick=async()=>{
          version++;clearTimeout(timer);conversationId=entry.conversation_id;pending=null;
          localStorage.setItem('dungeon-active-conversation',conversationId);restoring=true;controls();window.openDungeonChat();
          try{await restore(conversationId,version);}catch(error){showError(error);}
        };body.append(choose);
      }
      window.dungeonHUD.showPopup('Saved conversations',body);
    }catch(error){showError(error);}
    finally{restoring=false;controls();}
  };
  form.onsubmit=async event=>{
    event.preventDefault();if(busy||restoring)return;
    const message=pending?.saving?pending.message:input.value;if(!message?.trim())return;
    const current=++version;clearTimeout(timer);busy=true;controls();status.textContent='Saving your message…';
    try{
      if(!conversationId){const created=await api('/api/conversations/start',{});conversationId=created.conversation_id;localStorage.setItem('dungeon-active-conversation',conversationId);}
      pending=pending||{turn_id:'turn_'+crypto.randomUUID().replaceAll('-',''),message};
      posting=true;
      const drawer=document.getElementById('room-drawer'),openRoom=drawer&&!drawer.hidden?drawer.dataset.roomId:'';
      const response=api('/api/conversations/message',{conversation_id:conversationId,turn_id:pending.turn_id,message:pending.message,mode,...(openRoom?{room_id:openRoom}:{})});
      timer=setTimeout(()=>restore(conversationId,current).catch(error=>{if(current===version)showError(error);}),300);
      const result=await response;posting=false;clearTimeout(timer);
      if(current!==version)return;
      if(result.state==='UNSAVED_REPLY'){
        const row=node('p');row.append(node('strong','Fox · not saved: '),document.createTextNode(result.reply));log.append(row);
        pending.saving=true;status.textContent=result.archive.message;busy=false;controls();return;
      }
      if(result.result?.offer||result.offer){const offer=result.result?.offer||result.offer;lastTask=message;lastOffer=offer;pendingOffer={offer,message};}
      if(result.job_id){currentJob=result.job_id;await refresh();}
      if(result.draft){window.loadDungeonDraft(result.draft);window.switchDungeonView('designer');}
      if(result.state==='COMPLETED'&&input.value===message)input.value='';
      pending=null;busy=false;await restore(conversationId,current);
      const opened=result.result?.open_room||result.open_room,focus=result.result?.focus_board||result.focus_board;
      const gap=result.result?.private??result.private??result.result?.air_gap??result.air_gap;
      if(typeof gap==='boolean')setAirGap(gap).then(saved=>status.textContent=(saved.private?'Privacy mode on: ':'Outside AI allowed: ')+(saved.label||saved.dungeon_id)).catch(error=>status.textContent=error.message);
      if(focus)lastOffer={board_id:focus.board_id,label:focus.label};
      if(opened)window.openDungeonRoom?.(opened.room_id);
      const act=result.result?.action||result.action;
      if(act){
        if(!lastOffer)status.textContent='Tell Fox the task first, so it can pick the dungeon for it.';
        else runOnDesk(act.do,lastOffer.board_id,lastTask).then(()=>status.textContent=(act.do==='test'?'Testing ':'Crawling ')+lastOffer.label+' · progress below').catch(error=>status.textContent=error.message);
      }
      if(pendingOffer){log.append(offerCard(pendingOffer.offer,pendingOffer.message));log.scrollTop=log.scrollHeight;pendingOffer=null;}
      const runner=result.result?.runner||result.runner;
      if(runner)startRunner(runner);
      const brief=result.result?.picture_brief||result.picture_brief;
      if(brief){log.append(pictureCard(brief));log.scrollTop=log.scrollHeight;}
    }catch(error){posting=false;showError(error);}
    finally{posting=false;busy=false;controls();}
  };
  controls();
  if(conversationId)restore(conversationId,version).catch(showError);
  else api('/api/conversations/status').then(record=>{restoring=false;status.textContent=record.enabled?'Start a conversation. Saving is checked when you send.':'Conversation saving needs setup before you can send.';controls();}).catch(showError);
})();
