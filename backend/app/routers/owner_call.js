"use strict";

const login = document.querySelector("#login");
const controls = document.querySelector("#controls");
const call = document.querySelector("#call");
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
  if (!response.ok) throw new Error("Request refused");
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

call.onsubmit = async (event) => {
  event.preventDefault();
  call.querySelector("button").disabled = true;
  message.textContent = "Checking permission…";
  try {
    await post("start", {
      number: document.querySelector("#number").value.trim(),
      consent: document.querySelector("#consent").checked,
    });
    if (!stopping) message.textContent = "Attempt used. Wait for your phone to ring. There are no retries.";
  } catch {
    if (!stopping) message.textContent = "Call unconfirmed. Check the test authorization before trying again.";
  } finally {
    call.reset();
  }
};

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
