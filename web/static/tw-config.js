/* Tailwind (Play CDN) design tokens for AgentCare */
tailwind.config = {
  theme: {
    extend: {
      colors: {
        ink: { DEFAULT: '#0F2E3D', 700: '#1B4458', 600: '#2C5870', 500: '#3E6475', 400: '#5A7482', 300: '#8CA3AE', 200: '#D5E1E5', 100: '#E8EFF1', 50: '#F2F6F7' },
        tide: { DEFAULT: '#0B7A75', 700: '#09615D', 600: '#0B7A75', 200: '#A9D8D4', 100: '#D5EEEC', 50: '#EAF6F5' },
        triage: { DEFAULT: '#E9A23B', 700: '#8A5A0B', 300: '#F3C97F', 100: '#FBEBCF', 50: '#FDF6E8' },
        signal: { DEFAULT: '#C23B2E', 700: '#962B21', 100: '#F6D3CF', 50: '#FBECEA' },
      },
      fontFamily: {
        display: ['"Bricolage Grotesque"', 'ui-sans-serif', 'system-ui', 'sans-serif'],
        sans: ['Figtree', 'ui-sans-serif', 'system-ui', '-apple-system', 'Segoe UI', 'sans-serif'],
      },
      boxShadow: { card: '0 1px 2px rgba(15,46,61,.06), 0 6px 20px -8px rgba(15,46,61,.14)' },
    },
  },
};
