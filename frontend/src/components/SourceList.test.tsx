import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RenderedAnswer } from "./RenderedAnswer";

test("source details expose trust and timestamps only after expansion", async () => {
  const user = userEvent.setup();
  render(<RenderedAnswer content="" sources={[{
    source_id: "s1",
    title: "教务处公开通知",
    display_url: "https://www.teach.ustc.edu.cn/notice/1",
    institution: "中国科学技术大学教务处",
    domain: "www.teach.ustc.edu.cn",
    published_at: "2026-08-27T00:00:00Z",
    fetched_at: "2026-08-27T01:00:00Z",
    level: "official_primary",
    validity: "valid",
    citation: 1,
  }]} />);

  expect(screen.getByRole("button", { name: /查询过程与来源/ })).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByRole("button", { name: /查看原文：教务处公开通知/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("link", { name: /查看原文：教务处公开通知/ })).not.toBeInTheDocument();
  expect(screen.queryByText("官方一手")).not.toBeInTheDocument();
  expect(screen.queryByText("发布")).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: /查询过程与来源/ }));
  expect(screen.getByRole("link", { name: /查看原文：教务处公开通知/ })).toHaveAttribute(
    "href",
    "https://www.teach.ustc.edu.cn/notice/1",
  );
  expect(screen.getByText("官方一手")).toBeInTheDocument();
  expect(screen.getByText("中国科学技术大学教务处")).toBeInTheDocument();
  expect(screen.getByText("有效")).toBeInTheDocument();
  expect(screen.getByText("发布")).toBeInTheDocument();
  expect(screen.getByText("读取")).toBeInTheDocument();
  expect(screen.getAllByText(/2026\/08\/27/)).toHaveLength(2);
  await user.click(screen.getByRole("button", { name: /查询过程与来源/ }));
  expect(screen.queryByRole("link", { name: /查看原文：教务处公开通知/ })).not.toBeInTheDocument();
});

test("tool provenance directs users to the actual result rather than promising a text excerpt", async () => {
  render(<RenderedAnswer content="本次查询结果。" sources={[{
    source_id: "tool-one", title: "教务成绩查询", display_url: null, published_at: null,
    fetched_at: null, level: "tool_cache", validity: "cached", citation: 1,
  }]} />);
  await userEvent.click(screen.getByRole("button", { name: /查询过程与来源/ }));
  expect(screen.getByText(/校园服务接口，结果见本次回答或数据卡/)).toBeInTheDocument();
  expect(screen.queryByText("此回答未保留原文片段。")).not.toBeInTheDocument();
  expect(screen.getByText("缓存记录")).toBeInTheDocument();
});

test("a link-only PDF keeps its original link and explains why there is no excerpt", async () => {
  const url = "https://www.ustc.edu.cn/notice/example.pdf";
  render(<RenderedAnswer content="见附件[1]。" sources={[{
    source_id: "notice-pdf", title: "通知附件", display_url: url, published_at: null,
    fetched_at: null, level: "official_primary", validity: "active", citation: 1, excerpt_kind: "link_only",
  }]} />);
  await userEvent.click(screen.getByRole("button", { name: "查看来源 1" }));
  expect(screen.getByText("本次仅取得标题和链接，未取得正文。")).toBeVisible();
  expect(screen.getByRole("link", { name: "查看原文：通知附件" })).toHaveAttribute("href", url);
});

test.each([undefined, "web_page" as const])("web source without metadata derives its host from the safe original URL (%s)", async (excerpt_kind) => {
  render(<RenderedAnswer content="" sources={[{
    source_id: "web-one", title: "公开网页", display_url: "https://library.ustc.edu.cn/notice/1",
    published_at: null, fetched_at: null, level: "official_primary", validity: "active", citation: 1,
    excerpt_kind,
  }]} />);
  await userEvent.click(screen.getByRole("button", { name: /查询过程与来源/ }));
  expect(screen.getByText("library.ustc.edu.cn")).toBeInTheDocument();
  expect(screen.queryByText("本地知识库")).not.toBeInTheDocument();
});

test("a preview uses the safe host and a short excerpt, while the opened source retains the full text", async () => {
  const user = userEvent.setup();
  const excerpt = "开馆时请出示本人证件。".repeat(16) + "请妥善保管证件。";
  render(<RenderedAnswer content="请参考[3]。" sources={[{
    source_id: "web-three", title: "入馆须知", display_url: "https://library.ustc.edu.cn/notice/3",
    published_at: null, fetched_at: null, level: "unverified", validity: "unknown", citation: 3, excerpt,
  }]} />);
  const marker = screen.getByRole("button", { name: "查看来源 3" });
  await user.tab();
  const preview = await screen.findByRole("tooltip");
  expect(preview).toHaveTextContent("library.ustc.edu.cn");
  expect(preview).toHaveTextContent("待核验");
  expect(preview).toHaveTextContent("…");
  expect(preview).not.toHaveTextContent("请妥善保管证件");
  await user.click(marker);
  expect(document.activeElement).toHaveTextContent(excerpt);
  expect(screen.getByRole("link", { name: "查看原文：入馆须知" })).toHaveAttribute("rel", "noopener noreferrer");
});
