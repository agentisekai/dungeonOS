'use strict';
(function(){
  const el=(tag,text)=>{const n=document.createElement(tag);n.textContent=text;return n;};
  window.openDungeonStarter=async function(){
    const body=el('div',''),status=el('p','Loading the starter…');status.setAttribute('role','status');body.append(status);
    window.dungeonHUD.showPopup('Try a native starter',body);
    try{
      const response=await fetch('/starter_active_priorities.json');
      if(!response.ok)throw Error('The starter could not be loaded. Try again.');
      const starter=await response.json();
      body.replaceChildren(el('h3',starter.label),el('p',starter.description),el('h4','What you get'),el('p',starter.product),el('p',starter.scope));
      body.append(el('p','Runs as a script in your configured Docker sandbox. No model or API key is needed. Your current map is saved; opening this fresh starter replaces the request prompt and attachments with labeled sample data.'));
      const open=el('button','Open starter with sample input');open.type='button';
      open.onclick=async()=>{open.disabled=true;status.textContent='Opening a fresh starter…';try{await window.dungeonRequestDesk.loadStarter(starter);}catch(error){status.textContent=error.message;}finally{open.disabled=false;}};
      status.textContent='Nothing runs until you choose Test. A passing current-version report is required for Use.';
      body.append(open,status);
    }catch(error){status.textContent=error.message;}
  };
})();
