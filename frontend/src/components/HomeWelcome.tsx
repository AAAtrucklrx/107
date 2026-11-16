import { useAppearance } from "../appearance/AppearanceProvider";

export function HomeWelcome({ personal, greeting = "今天过得怎么样", name, date }: {
  personal: boolean; greeting?: string; name?: string; date?: string;
}) {
  const { style } = useAppearance();
  return <div className={`home-intro home-intro--${style}`}>
    <p className="home-eyebrow">{greeting}{name ? `，${name}` : ""}{date && <span> · {date}</span>}</p>
    <h1>今天想了解什么？</h1>
    <p className="home-description">{personal ? "从今天的课开始，或聊聊校园日常。" : "校园日常，随时来问。"}</p>
  </div>;
}
