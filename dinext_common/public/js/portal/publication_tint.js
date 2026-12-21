export function tintForeground(color) {
	if (typeof color !== "string" || !/^#[0-9a-f]{6}$/i.test(color)) return null;
	const [red, green, blue] = [1, 3, 5].map((index) => {
		const channel = parseInt(color.slice(index, index + 2), 16) / 255;
		return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
	});
	const luminance = red * 0.2126 + green * 0.7152 + blue * 0.0722;
	return luminance > Math.sqrt(0.0525) - 0.05 ? "#000" : "#fff";
}
