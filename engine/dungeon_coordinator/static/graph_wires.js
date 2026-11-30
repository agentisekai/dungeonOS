'use strict';
(function(root){
  const W=240,H=104,PAD=12,PIN_TOP=74,PIN=22,HEADER_Y=37;
  const GATE_STATIONS=['scope-guard','security-shield'];
  function isGate(room){return Boolean(room.gate_station_id)||GATE_STATIONS.includes(room.station_id);}
  function depPath(dep){const source=String(dep).split('.',1)[0];return String(dep).length>source.length?String(dep).slice(source.length+1):null;}
  // Input pins: declared inputs, then any file a wire delivers that is not declared yet.
  function inputPins(room){const pins=[...(room.inputs||[])];for(const dep of room.depends_on||[]){const path=depPath(dep);if(path&&!pins.includes(path))pins.push(path);}return pins;}
  function outputPins(room){return [...(room.outputs||[])];}
  function rows(room){return Math.max(1,inputPins(room).length,outputPins(room).length);}
  function height(room){return isGate(room)?H:Math.max(H,PIN_TOP+rows(room)*PIN+8);}
  function pinYAt(room,index,count){return isGate(room)?52+(index-(count-1)/2)*14:PIN_TOP+index*PIN+11;}
  function pinY(room,side,path){
    const pins=side==='in'?inputPins(room):outputPins(room),index=path==null?-1:pins.indexOf(path);
    if(index<0)return isGate(room)?52:HEADER_Y;
    return pinYAt(room,index,pins.length);
  }
  function clean(points){return points.filter((p,i)=>!i||p.x!==points[i-1].x||p.y!==points[i-1].y).filter((p,i,a)=>!i||i===a.length-1||!((a[i-1].x===p.x&&p.x===a[i+1].x)||(a[i-1].y===p.y&&p.y===a[i+1].y)));}
  function intersects(a,b,room){
    const left=room.ui.x-PAD,right=room.ui.x+W+PAD,top=room.ui.y-PAD,bottom=room.ui.y+height(room)+PAD;
    return a.y===b.y?a.y>top&&a.y<bottom&&Math.max(a.x,b.x)>left&&Math.min(a.x,b.x)<right:a.x>left&&a.x<right&&Math.max(a.y,b.y)>top&&Math.min(a.y,b.y)<bottom;
  }
  function length(points){let total=0;for(let i=1;i<points.length;i++)total+=Math.abs(points[i].x-points[i-1].x)+Math.abs(points[i].y-points[i-1].y);return total;}
  function route(source,target,rooms,index,path){
    const start={x:source.ui.x+W,y:source.ui.y+pinY(source,'out',path)},end={x:target.ui.x,y:target.ui.y+pinY(target,'in',path)};
    const escape={x:start.x+24,y:start.y},entry={x:end.x-24,y:end.y};
    const candidates=[];
    for(const x of [(escape.x+entry.x)/2,escape.x,entry.x])candidates.push([start,escape,{x,y:start.y},{x,y:end.y},entry,end]);
    const offsets=[-28-index%3*12,132+index%3*12];
    const ys=[...rooms.flatMap(r=>offsets.map(d=>r.ui.y+d)),Math.min(...rooms.map(r=>r.ui.y))-60-index*10,Math.max(...rooms.map(r=>r.ui.y+height(r)))+60+index*10];
    for(const y of ys)candidates.push([start,escape,{x:escape.x,y},{x:entry.x,y},entry,end]);
    let best=null,bestCost=Infinity;
    for(const candidate of candidates){
      const points=clean(candidate);let collisions=0;
      for(let i=1;i<points.length;i++)for(const room of rooms){if((i===1&&room.id===source.id)||(i===points.length-1&&room.id===target.id))continue;if(intersects(points[i-1],points[i],room))collisions++;}
      const cost=collisions*100000+length(points)+(points.length-2)*12;
      if(cost<bestCost){best=points;bestCost=cost;}
    }
    return best;
  }
  function routes(rooms){
    const byId=new Map(rooms.map(r=>[r.id,r]));const list=[];
    for(const target of rooms)for(const dep of target.depends_on||[]){const source=byId.get(dep.split('.',1)[0]);if(source){const path=depPath(dep);list.push({from:source.id,to:target.id,dep,path,points:route(source,target,rooms,list.length,path)});}}
    return list;
  }
  function crosses(route,all,segment){
    const a=route.points[segment-1],b=route.points[segment];if(a.y!==b.y)return [];
    const points=[];
    for(const other of all){if(other===route)continue;
      for(let i=1;i<other.points.length;i++){const c=other.points[i-1],d=other.points[i];
        if(c.x!==d.x)continue;
        if(c.x>Math.min(a.x,b.x)+10&&c.x<Math.max(a.x,b.x)-10&&a.y>Math.min(c.y,d.y)+6&&a.y<Math.max(c.y,d.y)-6)points.push(c.x);
      }
    }
    return [...new Set(points)].sort((x,y)=>a.x<b.x?x-y:y-x);
  }
  function path(route,all){
    let d=`M ${route.points[0].x} ${route.points[0].y}`;
    for(let i=1;i<route.points.length;i++){
      const a=route.points[i-1],b=route.points[i],direction=Math.sign(b.x-a.x);
      for(const x of crosses(route,all,i))d+=` L ${x-direction*7} ${a.y} A 7 7 0 0 ${direction>0?1:0} ${x+direction*7} ${a.y}`;
      d+=` L ${b.x} ${b.y}`;
    }
    return d;
  }
  function labelPoint(route){
    let longest=-1,best={x:route.points[0].x,y:route.points[0].y};
    for(let i=1;i<route.points.length;i++){const a=route.points[i-1],b=route.points[i],n=Math.abs(a.x-b.x)+Math.abs(a.y-b.y);if(n>longest){longest=n;best={x:(a.x+b.x)/2,y:(a.y+b.y)/2};}}
    return best;
  }
  const api={routes,path,labelPoint,crosses,height,pinY,pinYAt,inputPins,outputPins,isGate,depPath};if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.DungeonWires=api;
})(typeof window==='undefined'?globalThis:window);
