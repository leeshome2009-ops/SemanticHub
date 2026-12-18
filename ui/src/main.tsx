import React, { useState, useEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  PanelLeft,
  ChevronRight,
  ChevronDown,
  Search,
  Bell,
  CircleHelp,
  Check,
  LogOut,
  ClipboardCheck,
} from "lucide-react";
import {
  Data,
  Page,
  Asset,
  HubContext,
  useHub,
  sections,
  api,
  Dialog,
  Results,
  Empty,
  useRead,
  Avatar,
} from "./base";
import Graph from "./graph";
import {
  Editor,
  Detail,
  Admin,
  ReviewList,
  ReviewPanel,
  Catalog,
  Sources,
  Reverse,
} from "./govern";
import { Initialize } from "./initialize";
import { Releases } from "./releases";
import { Agent, Analysis } from "./intelligence";
import "./styles.css";
function readHash() {
  const [p, k] = location.hash.slice(1).split("/");
  try {
    return { p: (p || "graph") as Page, k: decodeURIComponent(k || "") };
  } catch {
    return { p: "graph" as Page, k: "" };
  }
}
function Finder() {
  const { go } = useHub();
  return (
    <Dialog title="搜索语义资产">
      <div className="finder">
        <Results choose={(a) => go("graph", a.code)} />
      </div>
    </Dialog>
  );
}
function PageState({ children }: { children: React.ReactNode }) {
  const hub = useHub();
  const needed = [
    "review",
    "audit",
    "init",
    "sources",
    "agent",
    "analysis",
  ].includes(hub.page);
  const path = needed
    ? "state?" + new URLSearchParams({ view: hub.page, focus: hub.focus })
    : "";
  const { value, message } = useRead<Data>(path);
  const all = React.useMemo(
    () => Object.fromEntries((value?.assets || []).map((a) => [a.code, a])),
    [value],
  );
  if (!needed) return children;
  if (!value) return message;
  return (
    <HubContext.Provider value={{ ...hub, all, data: value }}>
      {children}
    </HubContext.Provider>
  );
}
function Help() {
  const { data } = useHub();
  return (
    <Dialog title="使用指南">
      <div className="stack guide">
        <h3>探索语义图谱</h3>
        <p>
          单击节点查看口径，双击设为中心。拖动节点整理布局，拖动画布平移。点击关系线可查看规则。左上角选择中心资产，右侧切换为关系列表。
        </p>
        <h3>建立可信口径</h3>
        <p>
          导入数据源的元数据快照后，可直接定义指标，或在逆向解析中导入FineReport
          报表、FineBI 数据集、SmartBI 报表与业务主题、Python、SQL
          或已脱敏的历史 SQL
          日志。核对字段、筛选条件、粒度和同义词，再提交审核。
        </p>
        <h3>向 Agent 提供上下文</h3>
        <p>
          Agent
          调试使用当前身份检索已发布指标。未匹配时补充同义词，多口径命中时确认编码。通过归因分析页输入各分组的两期数据，可计算变化贡献并核对因素阈值。
        </p>
        <h3>权限与审计</h3>
        <p>
          数据开发可编辑和提交，管理员负责审核及授权。演示模式可从右上角切换身份，正式环境需使用独立令牌。时间统一按北京时间展示。
        </p>
        {data.downloadable && (
          <a
            href="/api/demo-release"
            download="SemanticHub.zip"
            className="textlink"
          >
            下载完整演示项目（含源码、前端构建和接入说明）
          </a>
        )}
      </div>
    </Dialog>
  );
}
function App() {
  const [data, set] = useState<Data>(),
    [route, navigate] = useState(readHash);
  const [modal, dialog] = useState<React.ReactNode>(),
    [notice, say] = useState(""),
    [menu, toggle] = useState(""),
    [error, fail] = useState("");
  const [collapsed, fold] = useState(false),
    [mobile, open] = useState(false);
  const timer = useRef<number>(0);
  const toast = (m: string) => {
    say(m);
    clearTimeout(timer.current);
    timer.current = window.setTimeout(() => say(""), 3400);
  };
  const close = () => {
    dialog(null);
    toggle("");
  };
  const go = (p: Page, k = "") => {
    close();
    open(false);
    navigate({ p, k });
    location.hash = p + (k ? "/" + encodeURIComponent(k) : "");
    document.querySelector("main")?.scrollTo(0, 0);
  };
  const reload = async () => {
    try {
      const state = await api("state?view=shell");
      if (!location.hash && state.role.id === "admin" && !state.total) {
        location.hash = "init";
        navigate({ p: "init", k: "" });
      }
      set(state);
      fail("");
    } catch (e: any) {
      fail(e.status === 401 ? "login" : e.message);
      set(undefined);
    }
  };
  useEffect(() => {
    reload();
    const change = () => {
      navigate(readHash());
      close();
    };
    const key = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        dialog(<Finder />);
      }
      if (e.key === "Escape") {
        toggle("");
        open(false);
      }
    };
    window.addEventListener("keydown", key);
    window.addEventListener("hashchange", change);
    return () => {
      window.removeEventListener("keydown", key);
      window.removeEventListener("hashchange", change);
    };
  }, []);
  async function mutate(
    path: string,
    body: any,
    success: string,
    method?: string,
  ) {
    try {
      await api(path, body, method);
      await reload();
      close();
      toast(success);
      return true;
    } catch (e: any) {
      toast(e.message);
      return false;
    }
  }
  const flash = notice && (
    <div role="status" className="flash">
      {notice}
    </div>
  );
  if (!data)
    return (
      <div className="splash">
        <img src="/mark.svg" width="46" />
        <h2>语义资产平台</h2>
        {error === "login" ? (
          <form
            className="stack"
            onSubmit={async (e) => {
              e.preventDefault();
              await mutate(
                "session",
                { token: new FormData(e.currentTarget).get("token") },
                "登录成功",
              );
            }}
          >
            <input
              required
              name="token"
              type="password"
              placeholder="输入访问令牌"
            />
            <button className="primary">登录</button>
          </form>
        ) : error ? (
          <>
            <p>{error}</p>
            <button onClick={reload}>重新加载</button>
          </>
        ) : (
          <small>加载资产中…</small>
        )}
        {flash}
      </div>
    );
  const admin = data.role.id === "admin",
    editor = admin || data.role.id === "editor";
  const can = (k: string) =>
    ["roles", "audit", "init", "releases"].includes(k)
      ? admin
      : ["review", "extract"].includes(k)
        ? editor
        : true;
  const groups = sections
    .map((s) => ({ group: s.group, items: s.items.filter((x) => can(x[0])) }))
    .filter((s) => s.items.length);
  const page = groups.some((s) => s.items.some(([p]) => p === route.p))
    ? route.p
    : "graph";
  const current = groups.find((g) => g.items.some(([p]) => p === page))!;
  const title = current.items.find(([p]) => p === page)![1];
  const all = Object.fromEntries(data.assets.map((a) => [a.code, a]));
  const inspect = (code: string) => dialog(<Detail code={code} key={code} />);
  const edit = (a?: Partial<Asset>) => dialog(<Editor seed={a} />);
  const pending = data.proposals.filter((p) => p.status === "pending");
  const switchTo = async (role: string) => {
    if (await mutate("session", { role }, "已切换演示身份")) go("graph");
  };
  const logo = (
    <div className="brand">
      <img src="/mark.svg" alt="" width={33} />
      <strong>语义资产平台</strong>
    </div>
  );
  return (
    <HubContext.Provider
      value={{
        data,
        all,
        admin,
        editor,
        page,
        focus: route.k,
        go,
        inspect,
        edit,
        toast,
        close,
        dialog,
        reload,
        mutate,
      }}
    >
      <div
        className={
          "shell " + (collapsed ? "collapsed " : "") + (mobile ? "mobile" : "")
        }
      >
        {mobile && (
          <div className="mobile-backdrop" onClick={() => open(false)} />
        )}
        <nav>
          {logo}
          <div className="nav-scroll">
            {groups.map((s) => (
              <section key={s.group}>
                <div className="group">{s.group}</div>
                {s.items.map(([p, n, Icon]) => (
                  <button
                    title={n}
                    key={p}
                    className={p === page ? "active" : ""}
                    onClick={() => {
                      go(p);
                      if (p === "roles") reload();
                    }}
                  >
                    <Icon size={18} />
                    <span>{n}</span>
                    {p === "review" && !!data.pending && (
                      <em>{data.pending}</em>
                    )}
                  </button>
                ))}
              </section>
            ))}
          </div>
          <div className="nav-foot">
            <span className="env-dot" />
            <span>{data.demo ? "演示环境" : "正式环境"}</span>
            <small>v1.1</small>
          </div>
        </nav>
        <div className="workspace">
          <header>
            <button
              title="收起或展开侧栏"
              className="plain"
              onClick={() =>
                innerWidth <= 900 ? open(!mobile) : fold(!collapsed)
              }
            >
              <PanelLeft size={19} />
            </button>
            <span className="rule" />
            <div className="crumb">
              <span>{current.group}</span>
              <ChevronRight size={14} />
              <b>{title}</b>
            </div>
            <button
              className="global-search"
              onClick={() => dialog(<Finder />)}
            >
              <Search size={16} />
              <span>搜索资产、指标、术语</span>
              <kbd>⌘ K</kbd>
            </button>
            <button
              className="plain"
              title="使用指南"
              onClick={() => dialog(<Help />)}
            >
              <CircleHelp size={19} />
            </button>
            <div className="dropdown">
              <button
                className="plain bell"
                title="通知"
                onClick={() => toggle(menu === "bell" ? "" : "bell")}
              >
                <Bell size={19} />
                {!!data.pending && <i />}
              </button>
              {menu === "bell" && (
                <>
                  <div className="dismiss" onClick={close} />
                  <div className="menu notifications">
                    <h4>待办通知 · {data.pending}</h4>
                    {pending.slice(0, 6).map((p) => (
                      <button
                        key={p.id}
                        onClick={() => {
                          toggle("");
                          dialog(<ReviewPanel p={p} />);
                        }}
                      >
                        <ClipboardCheck size={16} />
                        {p.asset.name} 待审核
                      </button>
                    ))}
                    {!data.pending && <Empty>暂无新通知</Empty>}
                    {editor && (
                      <button className="textlink" onClick={() => go("review")}>
                        进入审核中心
                      </button>
                    )}
                  </div>
                </>
              )}
            </div>
            <span className="rule" />
            <div className="dropdown">
              <button
                className="plain user"
                onClick={() => toggle(menu === "user" ? "" : "user")}
              >
                <Avatar name={data.user} />
                <span>{data.user}</span>
                <ChevronDown size={14} />
              </button>
              {menu === "user" && (
                <>
                  <div className="dismiss" onClick={close} />
                  <div className="menu usermenu">
                    <h4>
                      {data.user} · {data.role.name}
                    </h4>
                    {data.demo ? (
                      <>
                        <small>切换演示身份</small>
                        {[
                          ["admin", "平台管理员"],
                          ["editor", "数据开发"],
                          ["viewer", "业务分析师"],
                        ].map(([id, n]) => (
                          <button key={id} onClick={() => switchTo(id)}>
                            {n}
                            {id === data.role.id && <Check size={15} />}
                          </button>
                        ))}
                      </>
                    ) : (
                      <button
                        onClick={() =>
                          mutate("session", {}, "已退出", "DELETE")
                        }
                      >
                        <LogOut size={15} />
                        退出登录
                      </button>
                    )}
                  </div>
                </>
              )}
            </div>
          </header>
          <main key={JSON.stringify([page, route.k, data.user, data.role.id])}>
            <PageState>
              {page === "init" ? (
                <Initialize />
              ) : page === "releases" ? (
                <Releases />
              ) : page === "graph" ? (
                <Graph />
              ) : page === "agent" ? (
                <Agent />
              ) : page === "analysis" ? (
                <Analysis />
              ) : page === "review" ? (
                <ReviewList />
              ) : page === "sources" ? (
                <Sources />
              ) : page === "extract" ? (
                <Reverse />
              ) : page === "roles" || page === "audit" ? (
                <Admin />
              ) : (
                <Catalog />
              )}
            </PageState>
          </main>
        </div>
      </div>
      {modal}
      {flash}
    </HubContext.Provider>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
