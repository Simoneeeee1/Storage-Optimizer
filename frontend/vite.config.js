import { defineConfig } from 'vite';
import tailwindcss from '@tailwindcss/vite';

const origins = ['http://127.0.0.1:5173', 'http://localhost:5173'];
const headers = { 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer', 'X-Frame-Options': 'DENY' };

export default defineConfig({
  clearScreen: false,
  server: {
    // Porte fisse: il backend accetta soltanto queste origini locali.
    host: '127.0.0.1', port: 5173, strictPort: true,
    allowedHosts: ['localhost'], cors: { origin: origins }, headers,
    fs: { strict: true, deny: ['.env', '.env.*', '*.{crt,pem,key}', '**/.git/**'] },
  },
  preview: { host: '127.0.0.1', port: 5173, strictPort: true, allowedHosts: ['localhost'], cors: { origin: origins }, headers },
  plugins: [tailwindcss(), {
    name: 'storage-optimizer-startup',
    configureServer(server) {
      server.printUrls = () => {
        server.config.logger.info('Interfaccia pronta: http://127.0.0.1:5173/');
        server.config.logger.info('Accesso solo da questo computer. Backend previsto: http://127.0.0.1:8000/');
        server.config.logger.info('Ambiente di sviluppo: le modifiche ai file aggiornano la pagina. Ctrl+C arresta questo server.');
      };
    },
  }],
});
