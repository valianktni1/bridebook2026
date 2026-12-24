export default {
  framework: '@storybook/html-vite',
  stories: ['../stories/*.stories.js'],
  staticDirs: [{from:'../app/static',to:'/static'}],
  core: {disableTelemetry: true}
};
