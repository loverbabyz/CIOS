const descriptor = require('./descriptor.json');
exports.name = descriptor.id;
exports.inject = ['ciosAppViews'];
exports.apply = ctx => {
  ctx.effect(() => ctx.ciosAppViews.register(__dirname, descriptor));
};
