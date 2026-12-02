import * as Tabs from "@radix-ui/react-tabs";
import { GraduationCap, Plus } from "lucide-react";
import { useId } from "react";
import { familyCharacters, useAppearance } from "../appearance/AppearanceProvider";
import { homePromptGroupsFor } from "../data/starterPrompts";

interface HomeWelcomeProps {
  personal: boolean;
  greeting?: string;
  name?: string;
  date?: string;
  showPrompts?: boolean;
  onSelectPrompt: (question: string) => void;
}

export function HomeWelcome({
  personal, greeting = "你好", name, date, showPrompts = true, onSelectPrompt,
}: HomeWelcomeProps) {
  const { style, character } = useAppearance();
  const mascot = familyCharacters.find((member) => member.id === character) ?? familyCharacters[0];
  const promptHeadingId = useId();
  const groups = homePromptGroupsFor(personal);

  return (
    <div className={`home-intro home-intro--${style}`}>
      <header className="home-hero">
        <div className="home-hero__copy">
          <p className="home-eyebrow">
            <span>{greeting}{name && `，${name}`}</span>
            {date && <span className="home-hero__date">{date}</span>}
          </p>
          <h1>今天想了解什么？</h1>
          <p className="home-description">{personal
            ? "查今天的课表，也可以问选课、科研和校园办事。"
            : "无需登录就能查校历、找导师、看校园通知。个人课表需登录。"}
          </p>
        </div>
        <div className="home-hero__art" aria-hidden="true">
          {style === "frog"
            ? <img src={mascot.src} alt="" width="65" height="132" />
            : <GraduationCap size={62} strokeWidth={1.4} />}
        </div>
      </header>
      {showPrompts && (
        <section className="home-prompts" aria-labelledby={promptHeadingId}>
          <div className="home-prompts__heading">
            <h2 id={promptHeadingId}>常见问题</h2>
            <span>点击示例填入提问框</span>
          </div>
          <Tabs.Root defaultValue="quick">
            <Tabs.List className="home-prompts__categories" aria-label="问题分类">
              {groups.map((group) => (
                <Tabs.Trigger value={group.id} key={group.id}>{group.label}</Tabs.Trigger>
              ))}
            </Tabs.List>
            {groups.map((group) => (
              <Tabs.Content className="home-prompts__examples" value={group.id} key={group.id}>
                {group.questions.map((prompt) => (
                  <button type="button" key={prompt.title} onClick={() => onSelectPrompt(prompt.question)}>
                    <Plus size={15} aria-hidden="true" />
                    {prompt.title}
                  </button>
                ))}
              </Tabs.Content>
            ))}
          </Tabs.Root>
        </section>
      )}
    </div>
  );
}
