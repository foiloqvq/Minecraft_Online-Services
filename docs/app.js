"use strict";

const form = document.querySelector("#invite-form");
const input = document.querySelector("#invite-url");
const help = document.querySelector("#invite-help");

function roomLink(value) {
  const invitation = value.trim();
  if (!/^http:\/\//i.test(invitation)) {
    throw new Error("请粘贴电脑端生成的完整邀请链接。");
  }
  const url = new URL(invitation);
  if (url.protocol !== "http:" || url.username || url.password || url.search || url.hash ||
      !/^\/r\/[a-f0-9]{32}\/?$/.test(url.pathname)) {
    throw new Error("请粘贴电脑端生成的完整邀请链接。");
  }
  return url.href;
}

input.addEventListener("input", () => {
  input.removeAttribute("aria-invalid");
  help.textContent = "";
});

form.addEventListener("submit", (event) => {
  event.preventDefault();
  try {
    window.location.assign(roomLink(input.value));
  } catch {
    input.setAttribute("aria-invalid", "true");
    help.textContent = "请粘贴电脑端生成的完整邀请链接。";
    input.focus();
  }
});
