import type { CapacitorConfig } from '@capacitor/cli';

const config: CapacitorConfig = {
  appId: 'cn.xiaowo.app',
  appName: '小蛙助手',
  webDir: 'www',
  loggingBehavior: 'none',
  android: { allowMixedContent: false, webContentsDebuggingEnabled: false, adjustMarginsForEdgeToEdge: 'auto' },
  server: { hostname: 'localhost', androidScheme: 'https', cleartext: false },
  plugins: {
    CapacitorHttp: { enabled: false },
    CapacitorCookies: { enabled: false },
  },
};

export default config;
