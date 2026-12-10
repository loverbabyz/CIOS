"use strict";

// Bound to one browser document or one native member panel.
function createViewControls(root, api, getSpace, active = () => true) {
  const $ = selector => root.querySelector(selector);
  const dialog = $("dialog");
  function element(tag, text, style) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (style) node.className = style;
    return node;
  }
  function announce(message) {
    if (!active()) return;
    (dialog?.open ? $("#dialog-notice") : $("#notice")).textContent = message;
  }
  function guarded(callback) {
    return async (event) => {
      event.preventDefault();
      if (!active()) return;
      const control = event.currentTarget;
      const button = control.tagName === "FORM" ? event.submitter : control;
      if (button) button.disabled = true;
      try { await callback(event); }
      catch (error) { announce(error.message); }
      finally { if (button) button.disabled = false; }
    };
  }
  function button(text, callback, style = "secondary") {
    const node = element("button", text, style);
    node.type = "button";
    node.addEventListener("click", guarded(callback));
    return node;
  }
  function field(caption, control) {
    const label = element("label", caption);
    label.append(control);
    return label;
  }
  function select(placeholder, items) {
    const box = element("select");
    box.required = true;
    box.add(new Option(placeholder, ""));
    for (const item of items) box.add(new Option(item.name, item.id));
    return box;
  }
  function form(caption, callback, ...fields) {
    const node = element("form");
    const submit = element("button", caption, "primary");
    submit.type = "submit";
    node.append(...fields, submit);
    node.addEventListener("submit", guarded(callback));
    return node;
  }
  function modal(title, content, kind = "") {
    if (!active()) return;
    $("#dialog-title").textContent = title;
    $("#dialog-body").replaceChildren(content);
    $("#dialog-notice").textContent = "";
    dialog.dataset.kind = kind;
    if (!dialog.open) dialog.showModal();
  }
  function row(title, detail, ...controls) {
    const node = element("div", undefined, "row");
    const label = element("div");
    label.append(element("strong", title));
    if (detail) label.append(element("p", detail));
    node.append(label, ...controls);
    return node;
  }
  function section(title) {
    const node = element("section", undefined, "section");
    node.append(element("h2", title));
    return node;
  }
  const empty = (text) => element("p", text, "empty");
  const groups = async () => (await api("/api/groups")).groups;
  const groupPath = (g) => "/api/groups/" + g.id;
  const resources = () => "/api/spaces/" + getSpace() + "/resources";
  const noteTitle = (text) => text.trim().split(/\r?\n/)[0].slice(0, 64) || "笔记";
  return {$, dialog, element, announce, guarded, button, field, select, form, modal, row, section, empty, groups, groupPath, resources, noteTitle};
}
