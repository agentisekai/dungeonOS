'use strict';
(function(){
  const node=(tag,text)=>{const n=document.createElement(tag);if(text)n.textContent=text;return n;};
  window.openDungeonModuleForm=({board,values={},onApply})=>{
    const fields=board.intake_fields||[],answers={...values},root=node('form'),content=node('div');
    root.className='module-intake-form';root.append(node('p','These inputs are saved with your request. Only the fields needed by this module are shown.'),content);
    const apply=node('button','Apply inputs');apply.type='submit';root.append(apply);
    function render(){
      content.replaceChildren();
      const byId=Object.fromEntries(fields.map(f=>[f.id,f])),deps=f=>[...new Set([...(f.depends_on||[]),...Object.keys(f.when||{})])];
      const order=[];let pending=fields.map(f=>f.id);
      while(pending.length){const next=pending.filter(id=>deps(byId[id]).every(d=>order.includes(d)));if(!next.length)break;order.push(...next);pending=pending.filter(id=>!next.includes(id));}
      const effective={...answers},states={};
      for(const id of order){
        const field=byId[id],d=deps(field);let state=true;
        if(d.some(n=>states[n]===false)||Object.entries(field.when||{}).some(([n,v])=>Object.hasOwn(effective,n)&&effective[n]!==v))state=false;
        else if(d.some(n=>!Object.hasOwn(effective,n)||states[n]===null||states[n]===undefined))state=null;
        states[id]=state;
        if(state===true&&!Object.hasOwn(effective,id)&&Object.hasOwn(field,'default'))effective[id]=field.default;
      }
      for(const field of fields){
        if(states[field.id]!==true)continue;
        const row=node('label'),title=node('span',field.label||field.id.replaceAll('_',' ').replace(/^./,c=>c.toUpperCase()));row.append(title);
        const control=node(field.type==='enum'||field.type==='boolean'?'select':field.type==='string'?'textarea':'input');
        control.setAttribute('aria-label',field.label||field.id);control.dataset.inputField=field.id;
        if(control.tagName==='SELECT'){
          const blank=node('option','Choose…');blank.value='';control.append(blank);
          for(const choice of field.type==='boolean'?[true,false]:field.choices){const option=node('option',String(choice).replaceAll('_',' '));option.value=String(choice);control.append(option);}
        }else if(field.type==='integer'){
          control.type='number';control.step='1';if(field.minimum!==undefined)control.min=field.minimum;if(field.maximum!==undefined)control.max=field.maximum;
        }else control.maxLength=field.max_bytes||4096;
        control.required=field.required!==false;control.value=Object.hasOwn(effective,field.id)?String(effective[field.id]):'';
        control.oninput=()=>{
          if(control.value==='')delete answers[field.id];
          else answers[field.id]=field.type==='boolean'?control.value==='true':field.type==='integer'?Number(control.value):control.value;
        };
        control.onchange=()=>{control.oninput();render();};row.append(control);
        if(field.description)row.append(node('small',field.description));content.append(row);
      }
    }
    root.onsubmit=event=>{event.preventDefault();if(root.reportValidity()){onApply({...answers});}};
    render();window.dungeonHUD.showPopup((board.label||'Module')+' · Inputs',root);
  };
})();
