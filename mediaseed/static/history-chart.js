/* Only the drawing connects interrupted segments. Readouts, totals and recorded samples stay independent of these guides. */
globalThis.MediaSeedHistoryChart = (() => {
  const finite = value => typeof value === 'number' && Number.isFinite(value);
  function curve(points) {
    if (!points.length) return '';
    const pair = point => point.x.toFixed(2)+','+point.y.toFixed(2);
    let path = 'M'+pair(points[0]);
    const slopes = points.slice(1).map((p,i)=>(p.y-points[i].y)/Math.max(.000001,p.x-points[i].x));
    const tangent = i => {
      if (i===0) return slopes[0];
      if (i===points.length-1) return slopes.at(-1);
      const a=slopes[i-1], b=slopes[i];
      return a*b<=0 ? 0 : Math.sign(a)*Math.min(Math.abs((a+b)/2),3*Math.min(Math.abs(a),Math.abs(b)));
    };
    for(let i=1;i<points.length;i++){
      const a=points[i-1],b=points[i],dx=(b.x-a.x)/3;
      path+=' C'+pair({x:a.x+dx,y:a.y+dx*tangent(i-1)})+' '+pair({x:b.x-dx,y:b.y-dx*tangent(i)})+' '+pair(b);
    }
    return path;
  }
  // Keep the measured curves separate so their slopes never depend on an
  // observation across a gap. Join only their endpoints in the drawing.
  function trace(points, baseline) {
    const segments = [];
    for (const point of points) {
      if (!finite(point.y)) continue;
      if (!segments.length || point.breakBefore) segments.push([]);
      segments.at(-1).push(point);
    }
    const paths = segments.map(curve);
    const links = [];
    for (let i=1;i<segments.length;i++) {
      const a=segments[i-1].at(-1), b=segments[i][0];
      links.push('M'+a.x.toFixed(2)+','+a.y.toFixed(2)+' L'+b.x.toFixed(2)+','+b.y.toFixed(2));
    }
    const first=segments[0]?.[0], last=segments.at(-1)?.at(-1);
    let area='';
    if (finite(baseline) && first && last!==first) {
      const outline=paths.map((path,i)=>i ? 'L'+path.slice(1) : path).join(' ');
      area=outline+' L'+last.x.toFixed(2)+','+baseline+' L'+first.x.toFixed(2)+','+baseline+' Z';
    }
    return {path:paths.join(' '),links:links.join(' '),area};
  }
  function model(samples, key, interval = 900, width = 600, padding = {left:48,right:16}, options = {}) {
    let points = samples.filter(row => finite(row.at) && row.at > 0)
      .map(row => ({at:row.at, value:finite(row.stats?.[key]) ? row.stats[key] : null, gap:row.gapBefore === true || row.gapMetrics?.includes(key)}))
      .sort((a,b) => a.at-b.at);
    if(options.changes){
      const changes=points.filter((point,i)=>{
        const previous=points[i-1], next=points[i+1];
        const maxDelay=Math.max(1,interval)*1.5;
        if(previous && point.at-previous.at>maxDelay) point.gap=true;
        // A flat series still spans time. Preserve its last recorded value,
        // including the last real measurement immediately before a pause.
        return !previous || point.value!==previous.value || point.gap ||
          (point.value!==null && (!next || next.value===null || next.gap || next.at-point.at>maxDelay));
      }).slice(-60);
      // A repeated measurement can coincide with a change in a second
      // series. Keep the actual sample at that time, never fill a missing one.
      points=options.times ? points.filter(p=>p.at>=changes[0]?.at && options.times.has(p.at)) : changes;
    }
    const values=points.filter(p=>p.value!==null).map(p=>p.value);
    const low=values.length?Math.min(...values):0, high=values.length?Math.max(...values):1;
    const height=options.height||174, baseline=height-26, extent=baseline-24;
    const pad=high===low?Math.max(1,Math.abs(high)*.05):(high-low)*.08;
    const first=options.domain?.[0]??points[0]?.at??0, span=Math.max(1,(options.domain?.[1]??points.at(-1)?.at??first)-first);
    let previous=null, gaps=0;
    for(const point of points){
      point.x=points.length===1&&!options.domain?width/2:padding.left+(point.at-first)/span*(width-padding.left-padding.right);
      point.y=point.value===null?null:baseline-(point.value-low+pad)/(high-low+2*pad)*extent;
      const broken=!previous || previous.value===null || point.gap || (!options.changes&&point.at-previous.at>Math.max(1,interval)*1.5) ||
        (['uploaded','downloaded','real_uploaded','real_downloaded'].includes(key) && point.value!==null && point.value<previous.value);
      point.breakBefore=broken;
      if(previous && (broken || point.value===null))gaps++;
      previous=point;
    }
    return {points,...trace(points,baseline),width,height,low,high,yLow:baseline-pad/(high-low+2*pad)*extent,yHigh:baseline-(high-low+pad)/(high-low+2*pad)*extent,gaps,known:values.length};
  }
  function movement(series) {
    if (series.gaps || series.known < 2) return null;
    return series.points.at(-1).value - series.points[0].value;
  }
  let serial = 0;
  function mount(){
    const figure=element('figure',undefined,'insight-chart'),caption=element('span',undefined,'history-metric-label');
    const controls=element('div',undefined,'history-controls'),toolbar=element('div',undefined,'history-toolbar');
    const headline=element('figcaption',undefined,'history-headline'),valueGroup=element('div'),value=element('strong',undefined,'history-value');
    const badge=element('span',undefined,'history-source-badge');
    const change=element('div',undefined,'history-movement');
    const changeLabel=element('small'),changeAmount=element('strong');
    change.append(changeLabel,changeAmount);
    valueGroup.append(caption,value);headline.append(valueGroup,change);
    const source=element('p',undefined,'muted insight-chart-source'),empty=element('p',undefined,'muted');
    const ns='http://www.w3.org/2000/svg';
    const svgNode=(name,attrs={})=>{const node=document.createElementNS(ns,name);for(const [key,value] of Object.entries(attrs))node.setAttribute(key,value);return node;};
    const svg=svgNode('svg',{viewBox:'0 0 600 174',preserveAspectRatio:'none',role:'slider',tabindex:'0','aria-orientation':'horizontal'});
    const axis=svgNode('g',{'aria-hidden':'true',class:'history-axis'}),series=svgNode('g',{'aria-hidden':'true',class:'history-series'});
    const defs=svgNode('defs'),gradientId='history-wash-'+(++serial);
    const gradient=svgNode('linearGradient',{id:gradientId,x1:0,x2:0,y1:0,y2:1,gradientUnits:'objectBoundingBox'});
    for(const [offset,opacity] of [[0,.32],[.55,.13],[1,.015]]) {
      const stop=svgNode('stop',{offset,'stop-opacity':opacity});
      stop.style.stopColor='var(--history-color)';
      gradient.append(stop);
    }
    defs.append(gradient);
    const fill=svgNode('path',{class:'history-area','aria-hidden':'true'});
    fill.style.fill='url(#'+gradientId+')';
    const marker=svgNode('g',{'aria-hidden':'true',class:'history-marker'}),guide=svgNode('line',{y1:20,y2:150}),dot=svgNode('circle',{r:4});const halo=svgNode('circle',{r:9,class:'history-halo'});
    marker.append(guide,halo,dot);svg.append(defs,axis,series,marker);
    const readout=element('output',undefined,'history-readout'),range=element('div',undefined,'history-range'),startLabel=element('small'),endLabel=element('small');range.append(startLabel,endLabel);
    const gapNote=element('p',undefined,'muted history-gap-note');
    badge.id='history-note-'+serial;
    const details=element('details'),summary=element('summary');details.append(summary);
    const plot=element('div',undefined,'history-plot');
    plot.append(headline,empty,svg,range,readout,badge);
    figure.append(controls,toolbar,plot,details);
    let data={points:[]},key='',identity='',index=0,format=String,exact=String,when=String,signature='',tableSignature='',animation=null,lastArgs=null,multiple=[];
    function select(next){
      index=Math.max(0,Math.min(data.points.length-1,next));const point=data.points[index];if(!point)return;
      const selectedValue=multiple.length ? multiple.map(series=>{const value=series.byTime.get(point.at)?.value;return series.label+': '+(value==null?'—':series.exact(value));}).join(' · ') : point.value===null?t('Missing measurement'):exact(point.value);
      value.textContent=multiple.length ? t('All metrics') : point.value===null?t('Unknown'):format(point.value);
      value.title=selectedValue;
      const timestamp=element('time',when(point.at));
      timestamp.dateTime=new Date(point.at*1000).toISOString();
      readout.replaceChildren(timestamp);
      if (multiple.length) {
        const legend=element('div',undefined,'history-legend');
        for (const entry of multiple) {
          const at=entry.byTime.get(point.at);
          const line=element('div');
          line.style.setProperty('--swatch',entry.color);
          line.append(element('span',entry.label),element('b',at?.value == null ? '—' : entry.exact(at.value)));
          legend.append(line);
        }
        readout.append(legend);
      } else {
        readout.append(element('b',selectedValue));
      }
      const located=multiple.length?multiple.map(series=>series.byTime.get(point.at)).find(p=>p&&p.value!==null):point;
      marker.style.display='';
      const locatedValue=located?.value!=null;
      for(const pin of [dot,halo]) {
        pin.style.display=locatedValue&&!multiple.length?'':'none';
        pin.setAttribute('cx',point.x);
        pin.setAttribute('cy',located?.y??0);
      }
      for(const circle of marker.querySelectorAll('.history-crossing'))circle.remove();
      for(const entry of multiple) {
        const sample=entry.byTime.get(point.at);
        if(sample?.value==null) continue;
        const circle=svgNode('circle',{cx:point.x,cy:sample.y,r:3.5,class:'history-crossing'});
        circle.style.stroke=entry.color;
        marker.append(circle);
      }
      guide.setAttribute('x1',point.x);guide.setAttribute('x2',point.x);
      svg.setAttribute('aria-valuenow',index);svg.setAttribute('aria-valuetext',when(point.at)+' · '+selectedValue);
    }
    const pointAt=event=>{
      if(!data.points.length)return;const box=svg.getBoundingClientRect(),x=(event.clientX-box.left)/box.width*data.width;
      let nearest=0;data.points.forEach((point,i)=>{if(Math.abs(point.x-x)<Math.abs(data.points[nearest].x-x))nearest=i;});select(nearest);
    };
    svg.addEventListener('pointermove',event=>{if(event.pointerType==='mouse'||event.buttons)pointAt(event);});
    svg.addEventListener('pointerdown',event=>{pointAt(event);svg.focus({preventScroll:true});if(event.pointerType==='touch')svg.setPointerCapture?.(event.pointerId);});
    svg.addEventListener('keydown',event=>{
      const next={ArrowLeft:index-1,ArrowDown:index-1,ArrowRight:index+1,ArrowUp:index+1,Home:0,End:data.points.length-1}[event.key];
      if(next!==undefined){event.preventDefault();select(next);}
    });
    const reduced=()=>document.documentElement.dataset.reducedMotion==='true'||matchMedia('(prefers-reduced-motion: reduce)').matches;
    const stopMotion=()=>{if(document.hidden||reduced())animation?.cancel();};
    document.addEventListener('visibilitychange',stopMotion);
    matchMedia('(prefers-reduced-motion: reduce)').addEventListener('change',stopMotion);
    new MutationObserver(stopMotion).observe(document.documentElement,{attributes:true,attributeFilter:['data-reduced-motion']});
    const view={figure,controls,toolbar,interacting:()=>details.open||figure.matches(':hover,:focus-within'),update(samples,metric,options){
      lastArgs=[samples,metric,options];
      // CSS transforms during dialog entry must not become the persistent viewBox.
      const width=Math.max(180,svg.clientWidth||data.width||600);
      const height=Math.max(120,svg.clientHeight||data.height||174);
      const baseline=height-26;
      svg.setAttribute('viewBox','0 0 '+width+' '+height);
      guide.setAttribute('y2',baseline+2);
      const padding=options.series?.length ? {left:12,right:12} : options.rightAxis ?
        {left:11,right:Math.min(118,Math.max(86,width*.29))} : {left:48,right:16};
      const build=(entry,domain,times)=>model(entry.samples||samples,entry.key,entry.interval||options.interval,width,padding,{height,changes:options.changes,domain,times});
      multiple=(options.series||[]).map(entry=>({...entry,data:build(entry)}));
      if(multiple.length){
        const timestamps=multiple.flatMap(entry=>entry.data.points.map(p=>p.at));
        const domain=timestamps.length?[Math.min(...timestamps),Math.max(...timestamps)]:undefined;
        const times=new Set(timestamps);
        multiple=multiple.map(entry=>{
          const data=build(entry,domain,times);
          return {...entry,data,byTime:new Map(data.points.map(p=>[p.at,p]))};
        });
      }
      const next=multiple.length?{...multiple[0].data}:model(samples,metric,options.interval,width,padding,{height,changes:options.changes}),selectedAt=data.points[index]?.at;
      if(multiple.length){
        const union=new Map();for(const entry of multiple)for(const point of entry.data.points)union.set(point.at,point);
        next.points=[...union.values()].sort((a,b)=>a.at-b.at);
        next.known=Math.max(...multiple.map(entry=>entry.data.known));next.gaps=Math.max(...multiple.map(entry=>entry.data.gaps));
      }
      const nextIdentity=options.identity+':'+metric;
      const nextSignature=JSON.stringify([samples,options.series?.map(entry=>[entry.key,entry.samples,entry.interval]),metric,options.identity,locale(),width,height,options.interval,options.changes]);
      const changed=signature!==nextSignature;
      const wasSame=identity===nextIdentity;identity=nextIdentity;key=metric;data=next;format=options.format;exact=options.exact;when=options.when;
      const delta=movement(data);
      change.hidden=multiple.length>0 || delta===null || !Number.isFinite(delta) || options.live===true;
      changeLabel.textContent=t('Change shown');
      if(!change.hidden) {
        changeAmount.textContent=(delta>0?'+':delta<0?'−':'')+format(Math.abs(delta));
        change.title=t('Difference between the first and last points shown.');
      }
      caption.textContent=options.label;
      headline.hidden=options.hideHeadline===true || !data.known || multiple.length>0;
      plot.dataset.state=data.known?'ready':'empty';
      figure.classList.toggle('history-combined',multiple.length>0);
      figure.style.setProperty('--history-color',options.color||'var(--accent)');
      source.textContent=options.source||t('Tracker account totals · not local transfer speed');
      const connected=multiple.length ? multiple.some(entry=>entry.data.links) : !!data.links;
      badge.textContent=t(options.live?'Dots connect readings across a pause.':'Dots connect readings across a pause or counter reset.');
      badge.hidden=!connected;
      if(connected) svg.setAttribute('aria-describedby',badge.id);
      else svg.removeAttribute('aria-describedby');
      value.textContent=data.points.length?value.textContent:t('Unknown');
      gapNote.textContent=t('The table contains recorded values only.');gapNote.hidden=!connected;
      empty.hidden=data.known>1;
      empty.textContent=options.live?t('More samples needed'):options.changes&&data.known===1&&samples.filter(row=>finite(row.stats?.[metric])).length>1?t('The value is unchanged in this period.'):!data.points.length?t('History starts collecting now. Earlier account totals cannot be reconstructed.'):!data.known?t('No measurements for this metric.'):t('One sample saved. The chart appears as history grows.');
      svg.toggleAttribute('hidden',!data.known);readout.hidden=!data.known;range.hidden=!data.known;details.hidden=!data.points.length;
      svg.setAttribute('aria-label',options.label+' · '+(options.source||t('Tracker account totals'))+' · '+t('Use arrow keys to inspect recorded values'));
      svg.setAttribute('aria-valuemin',0);svg.setAttribute('aria-valuemax',Math.max(0,data.points.length-1));
      svg.setAttribute('aria-disabled',String(!data.points.length));svg.setAttribute('tabindex',data.points.length?'0':'-1');
      if(!changed)return;
      signature=nextSignature;axis.replaceChildren();series.replaceChildren();
      const extent=data.width-padding.left-padding.right;
      const divisions=extent>520?6:extent>300?4:3;
      for(let i=1;i<divisions;i++){
        const x=padding.left+extent*i/divisions;
        axis.append(svgNode('line',{x1:x,x2:x,y1:20,y2:baseline,class:'history-time-grid'}));
      }
      for(const [y,value] of (multiple.length?[[24,0],[(24+baseline)/2,0],[baseline,0]]:data.high===data.low?[[data.yHigh,data.high]]:[[data.yHigh,data.high],[(data.yHigh+data.yLow)/2,(data.high+data.low)/2],[data.yLow,data.low]])){
        const line=svgNode('line',{x1:padding.left,x2:data.width-padding.right,y1:y,y2:y});
        const text=svgNode('text',{x:options.rightAxis?data.width-padding.right+12:44,y:y+3,'text-anchor':options.rightAxis?'start':'end'});text.textContent=multiple.length?'':options.axisFormat?options.axisFormat(value,data.low,data.high):format(value);axis.append(line,text);
        if(options.rightAxis && text.textContent.length*6.4>padding.right-14) {
          text.setAttribute('textLength',padding.right-14);
          text.setAttribute('lengthAdjust','spacingAndGlyphs');
        }
      }
      for(const entry of (multiple.length?multiple:[{data,color:options.color}])){
        const path=svgNode('path',{d:entry.data.path.trim(),class:'history-line'});
        if(entry.color)path.style.stroke=entry.color;
        if(multiple.length){const title=svgNode('title');title.textContent=entry.label;path.append(title);}
        else {
          fill.setAttribute('d',data.area);
          series.append(fill);
          if(data.known>1 && data.known<=28) {
            for(const point of data.points) if(point.value!==null && !point.breakBefore)
              series.append(svgNode('circle',{cx:point.x,cy:point.y,r:2.4,class:'history-observed'}));
          }
        }
        if (entry.data.links) {
          // A fine unbroken stroke remains visible even on short spans and
          // small screens. The dotted overlay marks gaps without new samples.
          for (const name of ['history-link','history-dots']) {
            const link=svgNode('path',{class:name,d:entry.data.links});
            if(entry.color) link.style.stroke=entry.color;
            series.append(link);
          }
        }
        series.append(path);
        // Preserve the measured endpoints, including isolated observations.
        for(const [i,point] of entry.data.points.entries())if(point.value!==null&&(entry.data.points.length===1||point.breakBefore||!entry.data.points[i-1]||entry.data.points[i-1].value===null||!entry.data.points[i+1]||entry.data.points[i+1].value===null||entry.data.points[i+1].breakBefore)){const dot=svgNode('circle',{cx:point.x,cy:point.y,r:entry.data.points.length===1?4:2});if(entry.color)dot.style.fill=entry.color;series.append(dot);}
      }
      const shortTime=at=>new Date(at*1000).toLocaleString(locale(),options.live?
        {hour:'2-digit',minute:'2-digit',second:'2-digit'}:{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'});
      endLabel.hidden=data.points.length===1;
      startLabel.textContent=data.points.length?shortTime(data.points[0].at):'';
      endLabel.textContent=data.points.length?shortTime(data.points.at(-1).at):'';
      startLabel.title=data.points.length?when(data.points[0].at):'';
      endLabel.title=data.points.length?when(data.points.at(-1).at):'';
      summary.textContent=t('Show recorded values');
      const nextTableSignature=JSON.stringify([samples,options.series?.map(entry=>[entry.key,entry.samples]),metric,options.identity,locale()]);
      if(tableSignature!==nextTableSignature){
        const table=detailTable(t('History'),[['at',t('Time')],['value',t('Value')]],data.points.map((p,i)=>({at:when(p.at),value:multiple.length?multiple.map(series=>{const value=series.byTime.get(p.at)?.value;return series.label+': '+(value==null?'—':series.exact(value));}).join(' · '):p.value===null?t('Missing measurement'):exact(p.value)})));
        details.replaceChildren(summary,source,gapNote,table);tableSignature=nextTableSignature;
      }
      select(wasSame&&(!options.live||figure.matches(':focus-within,:hover'))&&data.points.some(p=>p.at===selectedAt)?data.points.findIndex(p=>p.at===selectedAt):data.points.length-1);
      animation?.cancel();
      if(!options.live&&!reduced()&&!document.hidden&&!figure.closest('[hidden]')&&typeof series.animate==='function')animation=series.animate([{opacity:.35},{opacity:1}],{duration:320,easing:'ease-out'});
    }};
    if(typeof ResizeObserver!=='undefined')new ResizeObserver(()=>{if(lastArgs)view.update(...lastArgs);}).observe(svg);
    return view;
  }
  return {model,mount,curve,trace,movement};
})();
