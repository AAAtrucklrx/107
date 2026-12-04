import { ChevronDown, Hand, RotateCcw, Volume2, VolumeX, EyeOff } from "lucide-react";
import { useEffect, useState } from "react";
import { PET_PREFERENCES, isPetSkin, petSkins, petCommand, readPetPreferences, resolveReducedMotion, savePetPreferences, type PetPreferences } from "./preferences";
import "./pet.css";

export function PetShortcut() {
  return <button type="button" className="pet-shortcut" aria-label="奶蛙互动菜单" onClick={() => petCommand("menu")}><Hand size={17} aria-hidden="true"/><span>奶蛙</span><ChevronDown size={14} aria-hidden="true"/></button>;
}

export function PetSettings() {
  const [preferences, setPreferences] = useState(readPetPreferences);
  const [systemReduced, setSystemReduced] = useState(() => typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches);
  const reducedMotion = resolveReducedMotion(preferences.reducedMotion, systemReduced);
  useEffect(() => {
    const update = (event: Event) => setPreferences((event as CustomEvent<PetPreferences>).detail);
    const media = typeof matchMedia === "function" ? matchMedia("(prefers-reduced-motion: reduce)") : null;
    const onMedia = () => setSystemReduced(!!media?.matches);
    onMedia();
    window.addEventListener(PET_PREFERENCES, update);
    media?.addEventListener?.("change", onMedia);
    return () => { window.removeEventListener(PET_PREFERENCES, update); media?.removeEventListener?.("change", onMedia); };
  }, []);
  const toggleSound = () => {
    const sound = !preferences.sound;
    savePetPreferences({ sound });
    if (sound) petCommand("greet");
  };
  return <section className="profile-settings pet-settings" aria-labelledby="pet-settings-title">
    <h2 id="pet-settings-title">奶蛙桌宠</h2>
    <button type="button" onClick={() => petCommand("menu")}><Hand size={20}/><span>和奶蛙玩一会儿<small>拖动、按头、戳肚子，双击大笑</small></span><ChevronDown size={17}/></button>
    <label className="pet-skin-setting">
      <span>常驻造型</span>
      <select value={preferences.skin} onChange={event => {
        const skin = event.currentTarget.value;
        if (isPetSkin(skin)) savePetPreferences({ skin });
      }}>
        {petSkins.map(skin => <option key={skin.id} value={skin.id}>{skin.label}</option>)}
      </select>
    </label>
    <button type="button" role="switch" aria-checked={preferences.sound} onClick={toggleSound}>{preferences.sound ? <Volume2 size={20}/> : <VolumeX size={20}/>}<span>互动声效<small>互动、提问与回答完成时播放</small></span><span className="profile-switch-track" aria-hidden="true"><span /></span></button>
    <button type="button" role="switch" aria-checked={preferences.gradeReaction} onClick={() => savePetPreferences({ gradeReaction: !preferences.gradeReaction })}><Hand size={20}/><span>成绩页互动<small>查看成绩时，让奶蛙回应一下</small></span><span className="profile-switch-track" aria-hidden="true"><span /></span></button>
    <button type="button" role="switch" aria-checked={reducedMotion} onClick={() => savePetPreferences({ reducedMotion: !reducedMotion })}><Hand size={20}/><span>减少动画<small>{preferences.reducedMotion === null ? `跟随系统 · ${reducedMotion ? "静态反馈，不播放动作" : "完整动画"}` : reducedMotion ? "静态反馈，不播放动作" : "已手动关闭 · 完整动画"}</small></span><span className="profile-switch-track" aria-hidden="true"><span /></span></button>
    {preferences.reducedMotion !== null && <button type="button" className="pet-follow-system" onClick={() => savePetPreferences({ reducedMotion: null })}><RotateCcw size={16}/><span>跟随系统</span></button>}
    <button type="button" onClick={() => petCommand("recall")}><RotateCcw size={20}/><span>召回奶蛙<small>回到角落，也能重新拖动</small></span></button>
    <button type="button" onClick={() => petCommand(preferences.hidden ? "recall" : "hide")}><EyeOff size={20}/><span>{preferences.hidden ? "显示奶蛙" : "收起奶蛙"}</span></button>
    <p className="pet-notice">奶蛙及衍生素材源自开源社区，与原 IP『奶龙』著作权方无官方关联，仅限校园非营利学习交流使用。</p>
  </section>;
}
