const instance='http://www.xbrl.org/2003/instance';
const currencies='http://www.xbrl.org/2003/iso4217';

export function xbrlUnitMeasures(numerator:unknown,denominator:unknown):boolean{
 if(!Array.isArray(numerator)||!numerator.length||numerator.length>8||
    !Array.isArray(denominator)||denominator.length>8)return false;
 for(const measures of [numerator,denominator]){
  for(let index=0;index<measures.length;index++){
   const value=measures[index];
   if(typeof value!=='string'||index>0&&measures[index-1]>value)return false;
   const match=/^\{([^{}]{1,512})\}([A-Za-z_][A-Za-z0-9_.-]{0,127})$/u.exec(value);
   if(!match||match[1]===instance&&!['pure','shares'].includes(match[2])||
      match[1]===currencies&&!/^[A-Z]{3}$/.test(match[2]))return false;
  }
 }
 const above=new Set(numerator);
 return denominator.every(measure=>!above.has(measure));
}
