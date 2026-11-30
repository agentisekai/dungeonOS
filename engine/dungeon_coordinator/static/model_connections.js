'use strict';
(function(){
  const $=id=>document.getElementById(id);
  const node=(tag,text,cls)=>{const e=document.createElement(tag);if(text)e.textContent=text;if(cls)e.className=cls;return e;};
  function settings(){return api('/api/model-connections');}
  let choices=[];
  function bindingStatus(){
    const choice=choices.find(c=>c.alias===$('rd-model').value);
    $('rd-model-status').textContent=choice?`${choice.state}. ${choice.public_room_required?'Requires a public room and workspace permission. ':''}Saving a selection does not enable inference or qualify the room.`:'This connection is not configured. Select an existing connection before running this room.';
  }
  async function bindRoom(room,current){
    const data=await settings();if(!current())return false;choices=data.connections;
    const selected=room.model||(room.model_tier==='player_2'?'local-reviewer':'local-worker');
    const select=$('rd-model');select.replaceChildren();
    for(const choice of choices){const option=node('option',`${choice.alias} · ${choice.model} · ${choice.state}`);option.value=choice.alias;select.append(option);}
    if(!choices.some(c=>c.alias===selected)){const missing=node('option',`${selected} · not configured`);missing.value=selected;select.prepend(missing);}
    select.value=selected;$('rd-model-binding').hidden=Boolean(room.station_id);bindingStatus();return true;
  }

  function candidateCard(candidate, roomContext, choose) {
    const card=node('article',null,'model-connection-card');
    const onDisk=new Intl.NumberFormat(undefined,{maximumFractionDigits:2}).format(candidate.bytes_on_disk/1024**3);
    const loaded=candidate.loaded_context_tokens;
    const state=loaded===null?'Installed · memory fit unverified':
      `Loaded at ${loaded.toLocaleString()} tokens${candidate.fits_room_context?'':` · room needs ${roomContext.toLocaleString()}`}`;
    card.append(node('h3',candidate.name),node('p',`${onDisk} GiB on disk`),node('strong',state));
    if(candidate.configured_aliases.length){
      card.append(node('p','Configured as '+candidate.configured_aliases.join(', '),'muted'));
    }else{
      card.append(node('p','Add a runner alias to use this model.','muted'));
    }
    if(choose&&candidate.enabled_aliases.length){
      const use=node('button','Select for room');use.type='button';
      use.onclick=()=>choose(candidate.enabled_aliases[0]);card.append(use);
    }
    return card;
  }
  function preflightControls(connections, preferred, choose) {
    const locals=connections.filter(c=>c.provider==='ollama');
    if(!locals.length)return null;
    const panel=node('details');
    panel.append(node('summary','Check installed Ollama models'));
    const label=node('label','Ollama connection');label.htmlFor='model-preflight-alias';
    const select=node('select');select.id='model-preflight-alias';
    for(const c of locals){
      const option=node('option',c.alias);option.value=c.alias;select.append(option);
    }
    if(locals.some(c=>c.alias===preferred))select.value=preferred;
    const check=node('button','Check models');check.type='button';
    const status=node('p',null,'muted');status.setAttribute('role','status');
    const list=node('div',null,'model-connection-list');
    select.onchange=()=>{status.textContent='';list.replaceChildren();};
    check.onclick=async()=>{
      const alias=select.value;
      const current=()=>panel.isConnected&&select.value===alias;
      check.disabled=true;select.disabled=true;list.replaceChildren();status.textContent='Checking installed models…';
      try{
        const data=await api('/api/model-connections/preflight',{alias});
        if(!current())return;
        status.textContent=data.models.length
          ? data.resident_check_available?'Run a room Test to verify its gate.':'Installed models found. Ollama did not report loaded models.'
          : 'No local models installed on this connection.';
        list.replaceChildren(...data.models.map(row=>candidateCard(row,data.room_context_tokens,choose)));
      }catch(error){if(current())status.textContent=error.message;}
      finally{check.disabled=false;select.disabled=false;}
    };
    panel.append(label,select,check,status,list);
    return panel;
  }
  async function openConnections(returnToRoom=false){
    const map=window.dungeonBoardEditor?.getMap(),roomId=$('room-drawer').dataset.roomId,content=JSON.stringify(map);
    const sameRoom=()=>window.dungeonBoardEditor?.getMap()===map&&JSON.stringify(map)===content&&$('room-drawer').dataset.roomId===roomId;
    const body=node('div',null,'model-connections');body.append(node('p','Loading connections…'));
    window.dungeonHUD.showPopup('Model Connections',body);
    try{
      const data=await settings();if(!body.isConnected)return;body.replaceChildren();
      function openRoom(){
        if(!body.isConnected||!sameRoom())return false;
        window.dungeonHUD.closeAll();$('room-drawer').hidden=false;return true;
      }
      function chooseForRoom(alias){
        const select=$('rd-model');
        if(Array.from(select.options).some(option=>option.value===alias)&&openRoom()){
          select.value=alias;bindingStatus();select.focus();
        }
      }
      if(returnToRoom){
        const back=node('button','← Back to room');back.type='button';back.onclick=openRoom;body.append(back);
      }
      const preflight=preflightControls(data.connections,
        returnToRoom?$('rd-model').value:data.defaults.Worker,returnToRoom?chooseForRoom:null);
      if(preflight)body.append(preflight);
      const label=node('label','Find a connection');label.htmlFor='model-connection-search';
      const search=node('input');search.id='model-connection-search';search.type='search';search.placeholder='Alias or model name';
      const count=node('p',null,'muted');count.setAttribute('role','status');
      const list=node('div',null,'model-connection-list');
      function render(){
        const query=search.value.toLocaleLowerCase();const rows=data.connections.filter(c=>(c.alias+' '+c.model).toLocaleLowerCase().includes(query));
        count.textContent=`${rows.length} connections · A–Z`;list.replaceChildren();
        for(const c of rows){
          const card=node('article',null,'model-connection-card');card.append(node('h3',c.alias),node('p',c.model),node('strong',c.state));
          if(c.default_for.length)card.append(node('p','Default for: '+c.default_for.join(', '),'muted'));
          if(c.public_room_required)card.append(node('p','Public room and workspace permission required.','muted'));
          list.append(card);
        }
        if(!rows.length)list.append(node('p','No matching connections.'));
      }
      search.oninput=render;body.append(label,search,count,list);render();
      const setup=node('details');setup.append(node('summary','Set up provider and room routing'));
      setup.append(node('p','First configure the provider in the native model manager for this profile. Credentials stay in its native key manager.'));
      const command=node('code','agent-isekai model');setup.append(command,node('p','For a named profile: agent-isekai --profile NAME model','muted'));
      setup.append(node('p','Then bind the room aliases in the DungeonOS runner JSON passed with --config. The default location is HERMES_HOME/dungeon-os/runner_config.json. Native provider setup does not change or enable these aliases.'));
      setup.append(node('p','Review the models entries and default_model, fox_model and designer_model bindings, then restart to load them. Inference requires explicit permission. Scripted starter modules can run without a model.'));
      body.append(setup);
    }catch(error){if(body.isConnected)body.replaceChildren(node('p',error.message));}
  }
  $('rd-model').onchange=bindingStatus;$('rd-model-manage').onclick=()=>openConnections(true);
  window.dungeonModelConnections={bindRoom};window.openDungeonModelConnections=openConnections;
})();
