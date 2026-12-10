exports.name = 'cios-accounts';
exports.apply = function(ctx) {
  ctx.inject(['ciosDesktopMenu'],scope=>scope.effect(()=>scope.ciosDesktopMenu.register(exports.name),'CIOS account menu'));
};
