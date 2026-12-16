// The Hub tab's native plugin. Pure menu and link logic lives in hub-menu.js
// (tested in test/hub.test.mjs).
import { registerPlugin } from '@capacitor/core';

export const HubView = registerPlugin('HubView');
export * from './hub-menu.js';
