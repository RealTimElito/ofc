import { test, expect, Page } from "@playwright/test";
async function signIn(page: Page,user:string) {
  await page.goto('/');
  await page.getByLabel('Username',{exact:true}).fill(user);
  await page.getByLabel('Password',{exact:true}).fill('synthetic-password-'+user);
  await page.getByRole('button',{name:'Sign in',exact:true}).click();
  await expect(page.getByRole('button',{name:'Sign out'})).toBeVisible();
}
async function signOut(page: Page) {
  await page.getByRole('button',{name:'Sign out'}).click();
  // The click does not await SessionGate's asynchronous logout request. Reloading
  // before the sign-in form returns can abort logout and retain the old session.
  await expect(page.getByLabel('Username',{exact:true})).toBeVisible();
  expect((await page.request.get('/api/auth/me')).status()).toBe(401);
}
test('author and independent reviewer publish only the approved revision; admin manages accounts',async({page})=>{
  // Model a slow logout so role switching cannot rely on local request timing.
  await page.route('**/api/auth/logout', async route => {
    await new Promise(resolve => setTimeout(resolve, 250));
    await route.continue();
  }, { times: 1 });
  await signIn(page,'author');
  await expect(page.getByText('BETA_SENTINEL')).toHaveCount(0);
  await page.getByRole('link',{name:'Alpha synthetic'}).click();
  const denied=await page.request.get('/api/reports/1/export.md');expect(denied.status()).toBe(409);
  await page.getByRole('button',{name:'Submit for review'}).click();
  await expect(page.getByLabel('Publication review')).toContainText('review');
  await signOut(page);
  await signIn(page,'reviewer');
  await page.getByRole('link',{name:'Alpha synthetic'}).click();
  const revision = (await (await page.request.get('/api/reports/1')).json()).current_revision_id;
  const evidence = page.getByRole('region',{name:'Revision evidence',exact:true});
  await evidence.getByRole('button',{name:'Open citation [S1]',exact:true}).focus();
  await page.keyboard.press('Enter');
  await expect(evidence.getByRole('heading',{name:'Exact cited evidence',exact:true})).toBeVisible();
  await expect(evidence.locator('.evidence-passage')).toContainText('Widgets 42 count in 2026-Q4.');
  await expect(evidence.getByRole('heading',{name:'Exact cited evidence',exact:true})).toBeInViewport();
  await expect(evidence.locator('.evidence-passage')).toBeInViewport();
  let releaseSearch!: () => void;
  const searchGate = new Promise<void>(resolve => { releaseSearch = resolve; });
  await page.route('**/evidence/search', async route => { await searchGate; await route.continue(); }, {times: 1});
  await evidence.getByLabel('Claim to find in frozen evidence').fill('Widgets 42 2026-Q4');
  await evidence.getByRole('button',{name:'Find candidate passages'}).click();
  await expect(evidence.getByRole('status')).toHaveText('Searching…');
  await expect(evidence.getByText(/No matching frozen evidence/)).toHaveCount(0);
  releaseSearch();
  await expect(evidence.getByRole('heading',{name:'Candidate passage [S1]',exact:true})).toBeVisible();
  await evidence.getByRole('button',{name:'Open exact citation [S1]',exact:true}).click();
  await expect(evidence.getByRole('heading',{name:'Exact cited evidence',exact:true})).toBeVisible();
  await page.getByLabel('Qualitative review notes').fill('Reviewed the frozen passage and confirmed the supported figure.');
  await page.getByRole('button',{name:'Approve revision'}).click();
  await expect(page.getByLabel('Publication review')).toContainText('approved');
  const download=page.waitForEvent('download');
  await page.getByRole('link',{name:'Export Word (.docx)',exact:true}).click();
  expect((await download).suggestedFilename()).toBe('report_1.docx');
  await signOut(page);
  await signIn(page,'author');await page.getByRole('link',{name:'Alpha synthetic'}).click();
  await page.getByRole('button',{name:'Publish to library'}).click();
  await expect(page.getByLabel('Publication review')).toContainText('published');
  await signOut(page);
  await signIn(page,'outsider');
  await expect(page.getByText('Alpha synthetic')).toHaveCount(0);
  expect((await page.request.get('/api/reports/1')).status()).toBe(404);
  expect((await page.request.get(`/api/reports/1/revisions/${revision}/evidence?citation=S1`)).status()).toBe(404);
  const csrf = (await page.context().cookies()).find(cookie => cookie.name === 'ofc_csrf')!.value;
  expect((await page.request.post(`/api/reports/1/revisions/${revision}/evidence/search`, {
    data: {query:'Widgets 42',mode:'keyword'}, headers:{'X-CSRF-Token':decodeURIComponent(csrf)},
  })).status()).toBe(404);
  await signOut(page);
  await signIn(page,'admin');await page.getByRole('link',{name:'Administration',exact:true}).click();
  await page.getByLabel('New username').fill('browser-created');
  await page.getByLabel('Initial password').fill('synthetic-created-password');
  await page.getByRole('button',{name:'Create account',exact:true}).click();
  await expect(page.getByRole('status')).toHaveText('Saved');
});
