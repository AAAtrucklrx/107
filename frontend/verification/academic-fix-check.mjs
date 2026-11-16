// Synthetic browser acceptance. No existing browser profile, school session, or remote API.
import { chromium, expect } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { apiFixture, session } from './fixtures.mjs';
const origin='http://127.0.0.1:5207', output=resolve('verification/academic-fix-2026-10-29'), at='2026-10-29T08:00:00.000Z';
await mkdir(output,{recursive:true});
const source={kind:'real',label:'合成验收数据',stale:false};
const meta={schema_version:1,grade_contract_version:2,scope:'account',owner:{student_id:'TEST-2026'},fetched_at:at};
const names=['甲','乙','丙','丁','戊','己','庚','辛'].map(n=>`合成教师${n}`);
const meeting=(id,weekday,teachers)=>({meeting_id:id,weekday,day:weekday===7?'周日':'周一',week_numbers:[8,9,10],weeks:'8–10周',periods:[1,2],period_label:'第1–2节',start_time:'07:50',end_time:'09:25',location:'合成实验室 A106',raw:'合成排课',teachers});
const courses=[
{lesson_id:'lab',lesson_code:'SYN-LAB-A',course_code:'SYN-LAB',course_name:'模拟与数字电路实验（合成）',teacher:names.join(','),credits:2,time:'全部排课原文',meetings:[meeting('a',7,names.slice(0,4)),meeting('b',7,names.slice(4))]},
{lesson_id:'phy',lesson_code:'SYN-PHY-A',course_code:'SYN-PHY',course_name:'大学物理实验（合成）',teacher:names.slice(0,3).join(','),credits:2,meetings:[meeting('c',1,names.slice(0,2)),meeting('d',1,names.slice(2,3))]},
];
const grades=[
{course_name:'跨学科实验与实践（合成等级制课程）',semester:'2026年春季学期',credits:2,score:null,score_display:'通过',grade_point:null,can_see:true},
{course_name:'数学分析（合成）',semester:'2026年春季学期',credits:5,score:89.5,score_display:'89.5',grade_point:3.7,can_see:true},
{course_name:'合成待评教课程',semester:'2026年春季学期',credits:1,score:99,score_display:'99',grade_point:4.3,can_see:false},
];
const schedule={...meta,semester:'2026年秋季学期',semester_code:'2026年秋季学期',semester_start:'2026-08-30',semester_end:'2027-01-15',week_start_day:0,total_weeks:20,current_week:9,calendar_source:'jw',week_dates:{},courses,unparsed_courses:[],source,limitations:['全部课程、身份与成绩均为合成验收数据。']};
const report={syntheticOnly:true,externalRequests:[],errors:[],checks:[],screenshots:[]};
const browser=await chromium.launch({headless:true});
try{
for(const width of [375,768]){
 const context=await browser.newContext({viewport:{width,height:900},locale:'zh-CN',timezoneId:'Asia/Shanghai',serviceWorkers:'block',reducedMotion:'reduce'});
 await context.route('**/*',async route=>{
  const url=new URL(route.request().url());if(url.origin!==origin){report.externalRequests.push(url.origin);return route.abort();}
  if(!url.pathname.startsWith('/api/'))return route.continue();const path=url.pathname.replace(/^\/api\/v1/,'');
  if(path==='/academic/overview')return route.fulfill({json:{...meta,identity:session.principal.profile,metrics:{gpa:3.812,completed_credits:25,current_credits:4,grade_count:3,weighted_score:87.625,arithmetic_score:null,failed_credits:0},grades,recent_grades:grades,source,limitations:[]}});
  if(path==='/academic/courses')return route.fulfill({json:{...meta,courses,grades,source,limitations:[]}});
  if(path==='/academic/schedule')return route.fulfill({json:schedule});
  if(path==='/academic/young')return route.fulfill({status:503,json:{error:{code:'SYNTHETIC',message:'无合成青春科大数据'}}});
  const value=structuredClone(apiFixture(path,route.request().method()));
  if(value===undefined)return route.fulfill({status:404,json:{error:{code:'SYNTHETIC',message:'未提供合成接口'}}});
  if(path==='/academic/program')Object.assign(value,meta,{source:{kind:'personal',label:'合成方案',stale:false}});
  return route.fulfill({json:value});
 });
 const page=await context.newPage();page.on('pageerror',e=>report.errors.push(e.message));await page.clock.install({time:new Date(at)});
 await page.goto(`${origin}/academic`,{waitUntil:'networkidle'});await expect(page.getByRole('heading',{name:'我的学业',exact:true})).toBeVisible();
 const noOverflow=async()=>expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBe(true);
 const snap=async name=>{const file=`${name}-${width}.png`;await page.screenshot({path:resolve(output,file),animations:'disabled'});report.screenshots.push(file);};
 await noOverflow();await snap('overview');
 const table=page.getByRole('table',{name:'2026年春季学期成绩'});await table.scrollIntoViewIfNeeded();
 await expect(table.getByRole('row',{name:/跨学科实验/})).toContainText('通过');await expect(table.getByRole('row',{name:/跨学科实验/})).toContainText('--');await expect(table.getByRole('row',{name:/合成待评教/})).toContainText('请先完成评教');await expect(table.getByText('99',{exact:true})).toHaveCount(0);await noOverflow();await snap('grades');
 await page.getByRole('tab',{name:'课程',exact:true}).click();await page.locator('.tabs-scroll').evaluate(el=>{el.scrollTop=0;});const cards=page.locator('details.course-arrangements');await expect(cards).toHaveCount(2);expect(await cards.evaluateAll(items=>items.every(item=>!item.open))).toBe(true);await expect(page.getByText('1 个上课安排 · 8 位教师',{exact:true})).toBeVisible();await noOverflow();await snap('courses-collapsed');
 await cards.first().getByText('查看排课与教师').click();await expect(cards.first()).toHaveAttribute('open','');await expect(cards.first()).toContainText('合成教师辛');await noOverflow();await snap('courses-expanded');
 await page.getByRole('tab',{name:'课表',exact:true}).click();await page.locator('.tabs-scroll').evaluate(el=>{el.scrollTop=0;});const events=page.locator('.schedule-event-card');await expect(events).toHaveCount(2);expect((await events.allTextContents()).every(text=>!text.includes('教师'))).toBe(true);await expect(page.locator('.schedule-event-card[data-conflict]')).toHaveCount(0);await expect(page.getByText('10月25日 - 10月31日',{exact:true})).toBeVisible();await noOverflow();await snap('schedule');
 report.checks.push({width,noPageOverflow:true,twoUniqueClasses:true,noTeacherPile:true,noSelfConflict:true,officialGrades:true,nullableGp:true,maskedScores:true,collapsedCourses:true,fullTeachersInDetails:true});await context.close();
}
}catch(error){report.errors.push(error.stack||String(error));}
finally{await browser.close();await writeFile(resolve(output,'report.json'),JSON.stringify(report,null,2)+'\n');console.log(JSON.stringify({checks:report.checks.length,errors:report.errors.length,externalRequests:report.externalRequests.length,output}));if(report.errors.length||report.externalRequests.length)process.exitCode=1;}
