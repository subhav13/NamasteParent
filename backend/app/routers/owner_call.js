"use strict";

const login = document.querySelector("#login");
const controls = document.querySelector("#controls");
const call = document.querySelector("#call");
const prepare = document.querySelector("#prepare");
const start = document.querySelector("#start");
const stopButton = document.querySelector("#stop");
const message = document.querySelector("#status");
let token = "";
let stopping = false;

async function post(action, body) {
  const headers = { "Content-Type": "application/json" };
  if (token) headers.Authorization = "Bearer " + token;
  const response = await fetch("/owner-call/" + action, {
    method: "POST", headers, body: JSON.stringify(body), redirect: "error", credentials: "omit",
  });
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}

login.onsubmit = async (event) => {
  event.preventDefault();
  const button = login.querySelector("button");
  button.disabled = true;
  try {
    const result = await post("login", {
      email: document.querySelector("#email").value,
      password: document.querySelector("#password").value,
    });
    token = result.access_token;
    login.hidden = true;
    controls.hidden = false;
    message.textContent = "";
    document.querySelector("#number").focus();
  } catch {
    message.textContent = "Sign-in failed. Check your owner account or try again later.";
  } finally {
    login.reset();
    button.disabled = false;
  }
};

async function submitTest(action) {
  if (stopping || !call.reportValidity()) return;
  const preparing = action === "prepare";
  prepare.disabled = start.disabled = true;
  message.textContent = "Checking permission…";
  try {
    await post(action, {
      number: document.querySelector("#number").value.trim(),
      consent: document.querySelector("#consent").checked,
    });
    if (stopping) return;
    if (preparing) {
      message.textContent = "Prepared. No call placed. After approval, confirm your number and consent again.";
      start.disabled = false;
    } else {
      message.textContent = "Attempt used. Wait for your phone to ring. There are no retries.";
    }
  } catch (error) {
    if (stopping) return;
    if (error.message === "403") {
      message.textContent = "Request refused. Check your number, sign-in and approval.";
      prepare.disabled = start.disabled = false;
    } else {
      message.textContent = "Outcome unknown. Do not retry. Ask the operator to verify the test.";
    }
  } finally {
    call.reset();
  }
}

call.onsubmit = (event) => {
  event.preventDefault();
  if (!prepare.disabled) submitTest("prepare");
};
start.onclick = () => submitTest("start");

stopButton.onclick = async () => {
  stopping = true;
  call.hidden = true;
  stopButton.disabled = true;
  try {
    await post("stop", {});
    message.textContent = "Stop requested. Hang up if your phone is connected.";
  } catch {
    message.textContent = "Stop unconfirmed. Hang up on your phone and try stopping again.";
    stopButton.disabled = false;
  }
};
