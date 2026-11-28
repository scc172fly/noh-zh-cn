function honTranslateMotd(item) {
    const tags = {
        patch: "版本更新",
        "patch notes": "更新公告",
        "patch update": "版本更新",
        cosmetic: "装饰",
        cosmetics: "装饰",
        cometics: "装饰",
        "cosmetic bundle": "装饰套装",
        "new hero": "新英雄",
        "new avatar": "新外观",
        "hotfix patch": "热修复",
        "patch maintenance": "版本维护",
        "payment options": "支付方式",
        "matchmaking update": "匹配更新",
        "jungle changes": "野区改动",
        moderation: "游戏管理",
        balance: "平衡调整",
        event: "活动",
        community: "社区",
    };
    const buttons = {
        "what changed": "查看改动",
        "code of conduct": "行为准则",
        "watch spotlight": "观看展示",
        "meet succubus": "认识 Succubus",
        "purchase jade": "购买 Jade",
        "apply now": "立即申请",
        "contact support": "联系客服",
        "more information": "了解详情",
    };
    const translation = honMotdTranslations[item.id];
    const tag = item.tagLabel || item.template;
    return {
        ...item,
        title: translation?.[0] ?? item.title,
        body: translation?.[1] ?? item.body,
        tagLabel: tags[tag.toLowerCase()] ?? item.tagLabel,
        ctas: item.ctas.map(button => ({
            ...button,
            label: buttons[button.label.toLowerCase()]
                ?? (button.action === "ViewPatchNotes" ? "查看更新公告" : button.label),
        })),
    };
}
