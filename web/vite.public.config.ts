import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { resolve } from 'node:path';
export default defineConfig({plugins:[react()], root:resolve(import.meta.dirname,'public-site'), base:'./', build:{outDir:resolve(import.meta.dirname,'public-dist'),emptyOutDir:true}});
