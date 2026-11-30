export const SCALAR_TRANSFORMATION_PROFILE='REGISTRY_2015_2022_SCALAR_V3';
export const SHORT_YEAR_TRANSFORMATION_PROFILE='REGISTRY_2015_2022_SCALAR_V4';
export const scalarTransformationProfile=(profile:unknown)=>profile===SCALAR_TRANSFORMATION_PROFILE||profile===SHORT_YEAR_TRANSFORMATION_PROFILE;

export type InlineTraceValue={
 kind:'nonFraction'|'nonNumeric';
 extracted_text:string;
 transformed_lexical:string;
 format:string|null;
 scale:string|null;
 sign:string|null;
};

const prefix='http://www.xbrl.org/inlineXBRL/transformation/';
const months=new Map<string,number>();
'January February March April May June July August September October November December'.split(' ').forEach((name,index)=>{
 for(const variant of [name,name.slice(0,3),name.toUpperCase(),name.slice(0,3).toUpperCase()])months.set(variant,index+1);
});
const monthName='('+[...months.keys()].join('|')+')';
const separator='[ ./,\\-\u00a0]+';
const spaces=(text:string)=>text.replace(/[ \t\r\n]+/g,' ').replace(/^ | $/g,'');
const short='([0-9]{1,2})',day=short+'(?:st|nd|rd|th|ST|ND|RD|TH)?';
const shortYearDates=new Set([
 'date-month-day-year','date-day-month-year','date-year-month-day',
 'date-monthname-day-year-en','date-day-monthname-year-en',
 'date-month-year','date-year-month','date-monthname-year-en','date-year-monthname-en',
]);
const partialDates=new Map([
 ['date-month-day','md'],['date-day-month','dm'],['date-monthname-day-en','Md'],['date-day-monthname-en','dM'],
 ['date-month-year','my'],['date-year-month','ym'],['date-monthname-year-en','My'],['date-year-monthname-en','yM'],
]);

function rejected():never{throw Error('Invalid retained inline transformation')}
function transformDate(text:string,name:string,legacy:boolean,shortYears:boolean):string{
 const monthFirst=legacy?'datemonthdayyearen':'date-monthname-day-year-en';
 const dayFirst=legacy?'datedaymonthyearen':'date-day-monthname-year-en';
 const numeric:Record<string,string>=legacy?{datemonthdayyear:'mdy',datedaymonthyear:'dmy'}:
  {'date-month-day-year':'mdy','date-day-month-year':'dmy','date-year-month-day':'ymd'};
 if(Array.from(text).length>128)rejected();
 const year=shortYears&&!legacy&&shortYearDates.has(name)?'([0-9]{4}|[0-9]{1,2})':'([0-9]{4})';
 const parseYear=(token:string)=>Number(token)+(token.length<4?2000:0);
 const partial=legacy?undefined:partialDates.get(name);
 if(partial){
  const fields:Record<string,string>={y:year,m:short,d:partial.includes('M')?day:short,M:monthName};
  const match=new RegExp('^'+[...partial].map(part=>fields[part]).join(separator)+'$').exec(text);
  if(!match||match[0]!==text)rejected();
  const components=new Map([...partial].map((part,index)=>[part,match[index+1]]));
  const month=components.has('M')?months.get(components.get('M')!)??0:Number(components.get('m'));
  if(month<1||month>12)rejected();
  const mm=String(month).padStart(2,'0');
  if(components.has('y')){
   const yyyy=parseYear(components.get('y')!);
   if(yyyy===0)rejected();
   return String(yyyy).padStart(4,'0')+'-'+mm;
  }
  const dayOfMonth=Number(components.get('d'));
  const lastDay=[31,29,31,30,31,30,31,31,30,31,30,31][month-1];
  if(dayOfMonth<1||dayOfMonth>lastDay)rejected();
  return '--'+mm+'-'+String(dayOfMonth).padStart(2,'0');
 }
 let numericYear:number,numericMonth:number,numericDay:number;
 if(name===monthFirst||name===dayFirst){
  const parts=name===monthFirst?[monthName,day,year]:[day,monthName,year];
  const match=new RegExp('^'+parts.join(separator)+'$').exec(text);
  if(!match||match[0]!==text)rejected();
  numericYear=parseYear(match[3]);
  numericMonth=months.get(match[name===monthFirst?1:2])??0;
  numericDay=Number(match[name===monthFirst?2:1]);
 }else{
  const order=Object.prototype.hasOwnProperty.call(numeric,name)?numeric[name]:null;
  if(!order)rejected();
  const match=new RegExp('^'+[...order].map(part=>part==='y'?year:short).join(separator)+'$').exec(text);
  if(!match||match[0]!==text)rejected();
  numericYear=parseYear(match[order.indexOf('y')+1]);
  numericMonth=Number(match[order.indexOf('m')+1]);
  numericDay=Number(match[order.indexOf('d')+1]);
 }
 const leap=numericYear%4===0&&(numericYear%100!==0||numericYear%400===0);
 const days=[31,leap?29:28,31,30,31,30,31,31,30,31,30,31];
 if(numericYear<1||numericMonth<1||numericMonth>12||numericDay<1||numericDay>days[numericMonth-1])rejected();
 return [String(numericYear).padStart(4,'0'),String(numericMonth).padStart(2,'0'),String(numericDay).padStart(2,'0')].join('-');
}

function normalizedUnsignedDecimal(whole:string,fraction:string):string{
 const major=whole.replace(/^0+/,'')||'0',minor=fraction.replace(/0+$/,'');
 return major+(minor?'.'+minor:'');
}

function unitDecimal(text:string,apostrophes:boolean):string{
 if(Array.from(text).length>256)rejected();
 const pattern=apostrophes?
  /^([0-9０-９.,，'`´’′＇]+)[^0-9０-９.,，'`´’′＇][^0-9０-９]*([0-9０-９]{1,2})[^0-9０-９]*$/u:
  /^([0-9０-９.,，]+)[^0-9０-９.,，][^0-9０-９]*([0-9０-９]{1,2})[^0-9０-９]*$/u;
 const match=pattern.exec(text);
 if(!match||match[0]!==text)rejected();
 const digits=(part:string)=>part.replace(/[０-９]/g,character=>String(character.charCodeAt(0)-0xff10));
 const whole=digits(match[1]).replace(/[^0-9]/g,'');
 if(!whole)rejected();
 return normalizedUnsignedDecimal(whole,digits(match[2]).padStart(2,'0'));
}

function numericInput(text:string,name:string,version:string):string{
 if(version!=='2015-02-26'){
  if(name==='fixed-zero')return '0';
  const apostrophes=name.endsWith('-apos');
  if(apostrophes){
   if(version!=='2022-02-16')rejected();
   name=name.slice(0,-5);
  }
  if(name==='num-unit-decimal')return unitDecimal(text,apostrophes);
  if(name!=='num-dot-decimal'&&name!=='num-comma-decimal')rejected();
  const comma=name==='num-comma-decimal',point=comma?',':'.';
  const fields=text.split(point);
  if(fields.length>2)rejected();
  const integer=fields[0].replace(comma?/[. \u00a0]/g:/[, \u00a0]/g,'');
  const whole=apostrophes?integer.replace(/['`´’′]/g,''):integer;
  const fraction=fields[1]?.replace(/[ \u00a0]/g,'');
  if(/[^0-9]/.test(whole)||fraction!==undefined&&(!fraction||/[^0-9]/.test(fraction))||!whole&&!fraction)rejected();
  if(apostrophes)return normalizedUnsignedDecimal(whole,fraction??'');
  return (whole||'0')+(fraction===undefined?'':'.'+fraction);
 }
 if(name==='zerodash'){
  if(!/^[-\u058a\u05be\u2010-\u2015\ufe58\ufe63\uff0d]$/.test(text))rejected();
  return '0';
 }
 const pattern=name==='numdotdecimal'?/^[0-9]{1,3}(?:[, \u00a0]?[0-9]{3})*(?:\.[0-9]+)?$/:
  name==='numcommadecimal'?/^[0-9]{1,3}(?:[. \u00a0]?[0-9]{3})*(?:,[0-9]+)?$/:
  name==='numdotdecimalin'?/^(?:[0-9]+(?:\.[0-9]+)?|(?:[0-9]{1,2}[, \u00a0])?(?:[0-9]{2}[, \u00a0])*[0-9]{3}(?:\.[0-9]+)?)$/:null;
 if(!pattern?.test(text))rejected();
 const unspaced=text.replace(/[ \u00a0]/g,'');
 return name==='numcommadecimal'?unspaced.replace(/\./g,'').replace(',','.'):unspaced.replace(/,/g,'');
}

function applyScale(text:string,scale:string|null,sign:string|null):string{
 if(!scale||! /^[+-]?[0-9]{1,2}$/.test(scale)||Math.abs(Number(scale))>18||sign!==null&&sign!=='-'||
    text.length>64||! /^[+-]?[0-9]+(?:\.[0-9]+)?$/.test(text))rejected();
 const [whole,fraction='']=text.replace(/^[+-]/,'').split('.');
 const digits=(whole+fraction).replace(/^0+/,'')||'0', exponent=Number(scale)-fraction.length;
 if(digits.length+Math.abs(exponent)+2>70)rejected();
 const boundary=digits.length+exponent;
 let result:string;
 if(exponent>=0)result=digits==='0'?'0':digits+'0'.repeat(exponent);
 else if(boundary>0)result=digits.slice(0,boundary)+'.'+digits.slice(boundary);
 else result='0.'+'0'.repeat(-boundary)+digits;
 return (text.startsWith('-')!==(sign==='-')?'-':'')+result;
}

/** Reapply the admitted transformation to retained text. Original XML is checked by the producer. */
export function inlineTraceValue(trace:InlineTraceValue,nil:boolean,hasUnit:boolean,profile:unknown=SCALAR_TRANSFORMATION_PROFILE):string{
 const {kind,format,scale,sign,extracted_text:text}=trace;
 const numeric=kind==='nonFraction';
 if(!numeric&&kind!=='nonNumeric'||hasUnit!==numeric||typeof text!=='string'||Array.from(text).length>16384)rejected();
 if(nil){
  if(format!==null||sign!==null||scale!==(numeric?'0':null))rejected();
  return text;
 }
 if(!numeric&&(scale!==null||sign!==null))rejected();
 if(format===null)return numeric?applyScale(text.replace(/^[ \t\r\n]+|[ \t\r\n]+$/g,''),scale,sign):text;
 if(typeof format!=='string'||format.length>256||!format.startsWith('{'+prefix))rejected();
 const end=format.indexOf('}');
 if(end<1)rejected();
 const version=format.slice(prefix.length+1,end),name=format.slice(end+1);
 const legacy=version==='2015-02-26';
 if(!legacy&&version!=='2020-02-12'&&version!=='2022-02-16')rejected();
 if(numeric)return applyScale(numericInput(spaces(text),name,version),scale,sign);
 switch(name){
  case 'booleantrue':if(legacy)return 'true';break;
  case 'booleanfalse':if(legacy)return 'false';break;
  case 'nocontent':if(legacy)return '';break;
  case 'fixed-true':if(!legacy)return 'true';break;
  case 'fixed-false':if(!legacy)return 'false';break;
  case 'fixed-empty':if(!legacy)return '';break;
  default:return transformDate(spaces(text),name,legacy,profile===SHORT_YEAR_TRANSFORMATION_PROFILE);
 }
 return rejected();
}
