/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Be Vietnam Pro"', '"Segoe UI"', 'Roboto', 'Arial', 'system-ui', 'sans-serif'],
      },
      colors: {
        'cinema-bg': '#09090E',
        'cinema-surface': '#14141F',
        'cgv-red': '#E50914',
        'cgv-gold': '#F5B73B',
        sweetbox: '#EC4899',
      },
    },
  },
  plugins: [],
}
