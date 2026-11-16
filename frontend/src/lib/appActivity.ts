/** App visibility only; never carries account, query or native plugin data. */
export const APP_ACTIVITY_EVENT = "xiaowa:app-activity";

let active = true;
export const readAppActive = (): boolean => active;

export function publishAppActivity(isActive: boolean) {
  active = isActive;
  window.dispatchEvent(new CustomEvent<boolean>(APP_ACTIVITY_EVENT, { detail: isActive }));
}
