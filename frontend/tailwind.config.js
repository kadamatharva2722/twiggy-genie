/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        canvas: '#FFFFFF',
        sidebar: '#F9FAFB',
        selected: '#F0F1F3',
        borderline: '#E4E6EB',
        ink: '#1C1E21',
        muted: '#65676B',
        accent: {
          DEFAULT: '#1D56D6',
          hover: '#1746B3',
          soft: '#EEF3FD',
        },
        ok: {
          DEFAULT: '#15803D',
          soft: '#F0FDF4',
        },
        warn: {
          DEFAULT: '#B45309',
          soft: '#FFFBEB',
        },
        danger: {
          DEFAULT: '#B91C1C',
          soft: '#FEF2F2',
        },
      },
      fontFamily: {
        sans: [
          '-apple-system',
          'BlinkMacSystemFont',
          '"Segoe UI"',
          'Roboto',
          'Helvetica',
          'Arial',
          'sans-serif',
        ],
        mono: [
          'ui-monospace',
          'SFMono-Regular',
          'Menlo',
          'Monaco',
          'Consolas',
          'monospace',
        ],
      },
      boxShadow: {
        composer: '0 2px 12px rgba(28, 30, 33, 0.06)',
        sheet: '0 -8px 24px rgba(28, 30, 33, 0.12)',
      },
    },
  },
  plugins: [],
};
