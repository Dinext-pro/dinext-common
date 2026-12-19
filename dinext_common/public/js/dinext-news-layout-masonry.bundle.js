dinext_common.mountNewsMasonry = (list, geometry) => {
	const cards = Array.from(list.children);
	let frame;
	const arrange = () => {
		frame = null;
		const { width, gap, columns } = geometry();
		if (!width) return;
		const heights = Array(columns).fill(0);
		const cardWidth = (width - gap * (columns - 1)) / columns;

		for (const card of cards) card.style.width = `${cardWidth}px`;
		const cardHeights = cards.map((card) => card.getBoundingClientRect().height);
		cards.forEach((card, index) => {
			const column = heights.indexOf(Math.min(...heights));
			card.style.insetInlineStart = `${column * (cardWidth + gap)}px`;
			card.style.top = `${heights[column]}px`;
			heights[column] += cardHeights[index] + gap;
		});
		list.style.height = `${Math.max(0, ...heights.map((height) => height - gap))}px`;
	};
	const resize = () => { frame ??= requestAnimationFrame(arrange); };
	const observer = new ResizeObserver(resize);
	for (const card of cards) observer.observe(card);
	return {
		resize,
		append(cells) {
			for (const card of cells) {
				cards.push(card);
				observer.observe(card);
			}
			resize();
		},
		destroy() {
			observer.disconnect();
			cancelAnimationFrame(frame);
		},
	};
};
