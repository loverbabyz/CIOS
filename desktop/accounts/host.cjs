exports.name = 'cios-accounts';
exports.inject = ['ciosAppViews'];
exports.apply = function(ctx) {
  ctx.effect(()=>ctx.ciosAppViews.register(__dirname,require('./descriptor.json')),'CIOS account screens');
  ctx.inject(['ciosDesktopMenu'],scope=>scope.effect(()=>scope.ciosDesktopMenu.register(exports.name),'CIOS account menu'));
};
