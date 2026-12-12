import { test, expect, Page } from "@playwright/test";
async function signIn(page: Page,user:string) {
  await page.goto('/');
  await page.getByLabel('Username',{exact:true}).fill(user);
  await page.getByLabel('Password',{exact:true}).fill('synthetic-password-'+user);
  await page.getByRole('button',{name:'Sign in',exact:true}).click();
  await expect(page.getByRole('button',{name:'Sign out'})).toBeVisible();
}
test('author and independent reviewer publish only the approved revision; admin manages accounts',async({page})=>{
  await signIn(page,'author');
  await expect(page.getByText('BETA_SENTINEL')).toHaveCount(0);
  await page.getByRole('link',{name:'Alpha synthetic'}).click();
  const denied=await page.request.get('/api/reports/1/export.md');expect(denied.status()).toBe(409);
  await page.getByRole('button',{name:'Submit for review'}).click();
  await expect(page.getByLabel('Publication review')).toContainText('review');
  await page.getByRole('button',{name:'Sign out'}).click();
  await signIn(page,'reviewer');
  await page.getByRole('link',{name:'Alpha synthetic'}).click();
  await page.getByLabel('Qualitative review notes').fill('Reviewed the frozen passage and confirmed the supported figure.');
  await page.getByRole('button',{name:'Approve revision'}).click();
  await expect(page.getByLabel('Publication review')).toContainText('approved');
  const download=page.waitForEvent('download');
  await page.getByRole('link',{name:'Export Word (.docx)',exact:true}).click();
  expect((await download).suggestedFilename()).toBe('report_1.docx');
  await page.getByRole('button',{name:'Sign out'}).click();
  await signIn(page,'author');await page.getByRole('link',{name:'Alpha synthetic'}).click();
  await page.getByRole('button',{name:'Publish to library'}).click();
  await expect(page.getByLabel('Publication review')).toContainText('published');
  await page.getByRole('button',{name:'Sign out'}).click();
  await signIn(page,'outsider');
  await expect(page.getByText('Alpha synthetic')).toHaveCount(0);
  expect((await page.request.get('/api/reports/1')).status()).toBe(404);
  await page.getByRole('button',{name:'Sign out'}).click();
  await signIn(page,'admin');await page.getByRole('link',{name:'Administration',exact:true}).click();
  await page.getByLabel('New username').fill('browser-created');
  await page.getByLabel('Initial password').fill('synthetic-created-password');
  await page.getByRole('button',{name:'Create account',exact:true}).click();
  await expect(page.getByRole('status')).toHaveText('Saved');
});
