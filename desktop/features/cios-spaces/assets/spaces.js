"use strict";

function newSpace() {
  const name = input(100);
  modal("创建协作空间", form("创建空间", async () => {
    await api("/api/groups", {name: name.value.trim()});
    await finish("spaces", "空间已创建。");
  }, field("空间名称", name)));
}
function invite(g) {
  const address = input(36);
  modal("邀请加入空间", form("发送邀请", async () => {
    await api(groupPath(g) + "/members", {address: address.value.trim()});
    await finish("spaces", "邀请已送达。");
  }, field("对方的邀请地址", address)));
}

const spaceRoles = {owner: "空间创建者", "agent-manager": "Agent 管理员", member: "成员"};

function confirmSpaceRole(group, member) {
  const grant = member.role === "member";
  const nextRole = grant ? "agent-manager" : "member";
  modal(grant ? "授予 Agent 管理员" : "撤销 Agent 管理员", form(grant ? "确认授予" : "确认撤销", async () => {
    await api(groupPath(group) + "/members/" + member.id + "/role", {role: nextRole});
    await finish("spaces", member.username + (grant ? " 已获得本空间的 Agent 管理权限。" : " 的 Agent 管理权限已撤销。"));
  }, row(member.username, group.name), element("p", grant ?
    "该成员可以安装、启用和停用本空间的 Agent 插件。每次使用私人资料仍需持有人授权。" :
    "撤销后，该成员将以普通成员身份继续参与协作。")));
}

async function spacesView() {
  const content = document.createDocumentFragment();
  const mine = section("我的邀请地址");
  const code = Object.assign(element("input"), {readOnly: true, value: space});
  mine.append(field("交给本域的空间创建者", code));
  content.append(mine);
  const {invitations} = await api("/api/invitations");
  for (const i of invitations) content.append(row(i.name, "来自 " + i.inviter, button("接受邀请", async () => {
    await api("/api/groups/" + i.group + "/members/" + i.membership + "/accept", {});
    await draw("已加入空间。");
  })));
  for (const g of await groups()) {
    const block = section(g.name);
    const {members, canAssignRoles} = await api(groupPath(g) + "/members");
    for (const member of members) {
      const isSelf = member.id === g.membership;
      const label = member.accepted ? spaceRoles[member.role] || "成员" : "邀请待接受";
      const item = row(member.username, label + (isSelf ? " · 我" : ""));
      item.setAttribute("role", "group");
      item.setAttribute("aria-label", member.username);
      if (canAssignRoles && !isSelf && member.accepted && ["member", "agent-manager"].includes(member.role)) {
        item.append(button(member.role === "member" ? "授予 Agent 管理员" : "撤销 Agent 管理员",
          () => confirmSpaceRole(g, member)));
      }
      block.append(item);
    }
    if (g.isOwner) block.append(button("邀请成员", () => invite(g)));
    content.append(block);
  }
  return content;
}

pages.set("spaces", {label: "空间与成员", render: spacesView, action: () => button("创建协作空间", newSpace)});
