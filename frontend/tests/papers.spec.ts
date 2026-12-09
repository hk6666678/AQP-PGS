import {test,expect} from '@playwright/test';
import {execFileSync} from 'node:child_process';
test('synthetic paper upload worker failure retry and replacement',async({page})=>{
 await page.goto('/');await page.getByLabel("学号 / 工号 / 管理员账号",{exact:true}).fill('synthetic-admin');await page.getByLabel('密码',{exact:true}).fill('Synthetic-password-123!');await page.getByRole('button',{name:'登录平台'}).click();await page.getByRole('button',{name:'Agent 智能问答'}).click();await expect(page.getByRole('heading',{name:'Agent 智能问答'})).toBeVisible();
 const session=await(await page.request.get('/api/me')).json();const headers={'X-CSRF-Token':session.csrf_token};const original=(await(await page.request.get(`/api/users/${session.user.id}/grants`)).json()).grants;
 async function grants(values:unknown){const me=await(await page.request.get('/api/me')).json();return page.request.put(`/api/users/${session.user.id}/grants`,{headers,data:{expected_version:me.user.version,request_id:crypto.randomUUID(),grants:values}});}
 try{
  expect((await grants(['basic','papers'].flatMap(category=>['maintain','view','identity','download'].map(operation=>({category,operation,college:'论文合成学院',major:'论文合成专业'}))))).status()).toBe(200);
  const workbook=execFileSync('../.venv/Scripts/python.exe',['-c',"import sys,io; from openpyxl import Workbook; w=Workbook();s=w.active;s.append(['AQP-PGS','basic','1']);s.append(['学号','姓名','所属学院','专业','培养层次','入学年份']);s.append(['PAPER-SYN-11','论文合成学生','论文合成学院','论文合成专业','硕士','2025']);o=io.BytesIO();w.save(o);sys.stdout.buffer.write(o.getvalue())"],{env:{...process.env,PYTHONUTF8:'1'}});
 const preview=await page.request.post('/api/imports/basic/preview',{headers,multipart:{source_department:'论文合成来源',file:{name:'synthetic.xlsx',mimeType:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',buffer:workbook}}});expect(preview.status()).toBe(200);const batch=await preview.json();expect((await page.request.post(`/api/imports/${batch.id}/confirm`,{headers})).status()).toBe(200);
 const students=await(await page.request.get('/api/students')).json();const student=students.items.find((s:{student_number:string})=>s.student_number==='PAPER-SYN-11');expect(student).toBeTruthy();
 await page.getByRole('button',{name:'学位论文上传',exact:true}).click();await page.getByLabel('研究生',{exact:true}).selectOption(String(student.id));await page.getByLabel('标题',{exact:true}).fill('合成论文闭环');await page.getByLabel('论文PDF').setInputFiles({name:'synthetic.pdf',mimeType:'application/pdf',buffer:Buffer.from('synthetic damaged PDF')});await page.getByLabel('已核对 PDF 涉及的全部学生').check();await page.getByRole('button',{name:'上传新版本并排队'}).click();await expect(page.getByText('文件损坏或不可用',{exact:false})).toBeVisible();await page.getByRole('button',{name:'重试解析',exact:true}).click();await expect(page.getByText('文件损坏或不可用',{exact:false})).toBeVisible();const [download]=await Promise.all([page.waitForEvent('download'),page.getByRole('link',{name:'下载原件'}).click()]);expect(download.suggestedFilename()).toBe('synthetic.pdf');
 let repeatedUploads = 0;
 await page.route('**/api/papers', route => {
   if (route.request().method() === 'POST') repeatedUploads++;
   return route.continue();
 });
 await page.getByLabel('论文PDF').setInputFiles({name:'renamed.pdf',mimeType:'application/pdf',buffer:Buffer.from('synthetic damaged PDF')});
 await page.getByLabel('已核对 PDF 涉及的全部学生').check();
 await page.getByRole('button',{name:'上传新版本并排队'}).click();
 await expect(page.getByRole('alert').filter({hasText:'该学生已上传相同的论文文件'})).toBeVisible();
 expect(repeatedUploads).toBe(0);

 } finally {if(original)await grants(original);}
});
