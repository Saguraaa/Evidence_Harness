import {defineConfig} from 'vitest/config';
import react from '@vitejs/plugin-react';
// test.css.include: vitest blanks CSS imports; theme.test.ts reads app.css as text to check the :root variables
export default defineConfig({plugins:[react()],server:{host:'127.0.0.1',port:5173,proxy:{'/api':'http://127.0.0.1:8766'}},test:{css:{include:[/app\.css/]}}});
