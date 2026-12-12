import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { markdownToHtml } from "./markdownPreview";
import SessionGate from "./SessionGate";
afterEach(()=>{cleanup();vi.restoreAllMocks();});
it("does not render executable links or raw HTML",()=>{
  const html=markdownToHtml('[click](javascript:alert(1)) <img src="https://evil.invalid/x" onerror="alert(1)">\n\n| A | B |\n| --- | --- |\n| 1 | 2 |');
  const el=document.createElement('div');el.innerHTML=html;
  expect(el.querySelector('img,script,iframe,[href]')).toBeNull();
  expect(el.querySelectorAll('td').length).toBe(2);
});
it("renders local login and reports failed credentials",async()=>{
  vi.spyOn(globalThis,'fetch').mockImplementation(async()=>new Response(JSON.stringify({detail:'Login required'}),{status:401,headers:{'Content-Type':'application/json'}}));
  render(<SessionGate><p>Private content</p></SessionGate>);
  await screen.findByText('Sign in to OFC');
  expect(screen.queryByText('Private content')).toBeNull();
  fireEvent.change(screen.getByLabelText('Username'),{target:{value:'author'}});
  fireEvent.change(screen.getByLabelText('Password'),{target:{value:'incorrect'}});
  fireEvent.click(screen.getByRole('button',{name:'Sign in'}));
  await waitFor(()=>expect(screen.getByRole('alert').textContent).toContain('Login required'));
});
