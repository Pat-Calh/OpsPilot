import { defineConfig } from 'vite';
// Forward development API calls to synthetic mode. The lab serves its own built UI.
export default defineConfig({server:{proxy:{'/api':'http://127.0.0.1:8000'}}});
